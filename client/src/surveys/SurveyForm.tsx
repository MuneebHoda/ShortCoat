import { useEffect, useId, useRef, useState, type FormEvent } from "react";

import type {
  PriceBand,
  Rating,
  SurveyPayload,
  SurveyTarget,
  Willingness,
} from "./api";
import { useSurvey } from "./use-survey";
import "./surveys.css";

type Answers = {
  usefulness?: Rating;
  realism?: Rating;
  confidenceAfter?: Rating;
  wouldPay?: Willingness;
  priceBand?: PriceBand;
};
function NextDate({ value }: { value: string | null }) {
  return value ? (
    <p>
      Next feedback availability:{" "}
      <time dateTime={value}>
        {new Date(value).toLocaleString(undefined, {
          dateStyle: "long",
          timeStyle: "short",
        })}
      </time>
      .
    </p>
  ) : null;
}
function SurveyForm({ target }: { target: SurveyTarget }) {
  const { state, send, close, retryStatus, frozen } = useSurvey(target);
  const [answers, setAnswers] = useState<Answers>({});
  const id = useId();
  const feedback = useRef<HTMLDivElement>(null);
  const postReport = target.context === "post_report";
  const terminal =
    state.phase === "done" ||
    state.phase === "closed" ||
    state.phase === "error";
  useEffect(() => {
    if (terminal) feedback.current?.focus();
  }, [terminal, state.phase]);
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (state.phase === "sending") return;
    if (!Object.values(answers).some((value) => value !== undefined)) {
      setAnswers({});
      close();
      return;
    }
    const payload: SurveyPayload = {
      schemaVersion: 1,
      submissionId: crypto.randomUUID(),
      ...target,
      ...answers,
    };
    void send(payload);
  }
  function dismiss() {
    setAnswers({});
    close();
  }
  const retryable =
    state.phase === "error" &&
    ["network", "unavailable", "invalid_response"].includes(state.error.code);
  return (
    <section className="survey-panel" aria-labelledby={`${id}-title`}>
      <h2 id={`${id}-title`}>
        {postReport ? "A moment to reflect" : "Help shape future practice"}
      </h2>
      <p id={`${id}-intro`}>
        Optional feedback. Answer any question or skip them all. This does not
        change your interview allowance.
      </p>
      {state.phase === "loading" ? (
        <div role="status" aria-label="Checking feedback availability">
          <div className="survey-loading" aria-hidden="true" />
          <div className="survey-loading" aria-hidden="true" />
          <p>Checking feedback availability…</p>
          <button className="survey-secondary" type="button" onClick={dismiss}>
            Skip feedback
          </button>
        </div>
      ) : state.phase === "closed" ? (
        <div ref={feedback} role="status" tabIndex={-1}>
          <p>Feedback closed. No further request will be sent.</p>
        </div>
      ) : state.phase === "done" ? (
        <div ref={feedback} role="status" tabIndex={-1}>
          <p>
            {state.code === "skipped"
              ? "Feedback skipped. No answers were saved."
              : state.code === "duplicate"
                ? "Your feedback was already received. Thank you."
                : "Thank you. Your feedback was received."}
          </p>
          <NextDate value={state.nextEligibleAt} />
        </div>
      ) : state.phase === "ready" && !state.status.canSubmit ? (
        <div role="status">
          <p>
            {postReport
              ? "Feedback is not available for this report."
              : "Feedback is not available again yet."}
          </p>
          <NextDate value={state.status.nextEligibleAt} />
          <button
            className="survey-secondary"
            type="button"
            onClick={retryStatus}
          >
            Check feedback availability
          </button>
        </div>
      ) : state.phase === "error" && !state.attempted ? (
        <div ref={feedback} tabIndex={-1}>
          <p role="alert" className="survey-error">
            {state.error.message}
          </p>
          <NextDate value={state.error.nextEligibleAt} />
          <div className="survey-actions">
            {retryable && (
              <button className="button" type="button" onClick={retryStatus}>
                Try availability again
              </button>
            )}
            <button
              className="survey-secondary"
              type="button"
              onClick={dismiss}
            >
              Skip feedback
            </button>
          </div>
        </div>
      ) : (
        <form
          onSubmit={submit}
          aria-describedby={`${id}-intro`}
          aria-busy={state.phase === "sending"}
        >
          {state.phase === "error" && (
            <div ref={feedback} tabIndex={-1}>
              <p role="alert" className="survey-error">
                {state.error.message}
              </p>
              <NextDate value={state.error.nextEligibleAt} />
              {retryable && (
                <p>
                  Your answers are held only in this open page. Retry sends the
                  same attempt without changing it.
                </p>
              )}
            </div>
          )}
          <fieldset
            disabled={frozen || state.phase === "sending"}
            aria-label="Optional feedback questions"
          >
            {postReport &&
              (
                [
                  [
                    "usefulness",
                    "How useful was the report?",
                    "1 — Not useful · 5 — Very useful",
                  ],
                  [
                    "realism",
                    "How realistic did the interview feel?",
                    "1 — Not realistic · 5 — Very realistic",
                  ],
                  [
                    "confidenceAfter",
                    "How confident do you feel about your next interview?",
                    "1 — Not confident · 5 — Very confident",
                  ],
                ] as const
              ).map(([key, label, help]) => (
                <fieldset key={key} aria-describedby={`${id}-${key}-help`}>
                  <legend>{label}</legend>
                  <p id={`${id}-${key}-help`}>{help}</p>
                  <div className="survey-options">
                    {([1, 2, 3, 4, 5] as const).map((value) => (
                      <label className="survey-option" key={value}>
                        <input
                          type="radio"
                          name={`${id}-${key}`}
                          value={value}
                          checked={answers[key] === value}
                          onChange={() =>
                            setAnswers((current) => ({
                              ...current,
                              [key]: value,
                            }))
                          }
                        />
                        {value}
                      </label>
                    ))}
                    <label className="survey-option">
                      <input
                        type="radio"
                        name={`${id}-${key}`}
                        checked={answers[key] === undefined}
                        onChange={() =>
                          setAnswers((current) => ({
                            ...current,
                            [key]: undefined,
                          }))
                        }
                      />
                      No answer
                    </label>
                  </div>
                </fieldset>
              ))}
            <fieldset>
              <legend>Would you pay for another practice interview?</legend>
              <div className="survey-options">
                {(
                  [
                    ["yes", "Yes"],
                    ["maybe", "Maybe"],
                    ["no", "No"],
                    [undefined, "No answer"],
                  ] as const
                ).map(([value, label]) => (
                  <label className="survey-option" key={label}>
                    <input
                      type="radio"
                      name={`${id}-wouldPay`}
                      checked={answers.wouldPay === value}
                      onChange={() =>
                        setAnswers((current) => ({
                          ...current,
                          wouldPay: value,
                        }))
                      }
                    />
                    {label}
                  </label>
                ))}
              </div>
            </fieldset>
            <label className="survey-select-label" htmlFor={`${id}-price`}>
              What price per practice interview would you consider?
            </label>
            <select
              id={`${id}-price`}
              value={answers.priceBand ?? ""}
              onChange={(event) =>
                setAnswers((current) => ({
                  ...current,
                  priceBand: (event.target.value || undefined) as
                    PriceBand | undefined,
                }))
              }
            >
              <option value="">No answer</option>
              <option value="5">$5</option>
              <option value="10">$10</option>
              <option value="15">$15</option>
              <option value="20_plus">$20 or more</option>
              <option value="wont_pay">I wouldn’t pay</option>
            </select>
          </fieldset>
          <div className="survey-actions">
            {(!(state.phase === "error") || retryable) && (
              <button
                className="button"
                type="submit"
                disabled={state.phase === "sending"}
              >
                {state.phase === "sending"
                  ? "Sending feedback…"
                  : frozen
                    ? "Retry same feedback"
                    : "Send feedback"}
              </button>
            )}
            <button
              className="survey-secondary"
              type="button"
              disabled={state.phase === "sending"}
              onClick={dismiss}
            >
              Skip feedback
            </button>
          </div>
          <p>
            There is no free-text response. Skipping sends nothing. Answers are
            not saved in browser storage.
          </p>
        </form>
      )}
    </section>
  );
}

export function PostReportSurvey({ interviewId }: { interviewId: string }) {
  return (
    <SurveyForm
      key={interviewId}
      target={{ context: "post_report", interviewId }}
    />
  );
}
export function ComingSoonSurvey() {
  return <SurveyForm target={{ context: "coming_soon" }} />;
}
