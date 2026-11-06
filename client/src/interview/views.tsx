import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";

import type { InterviewController } from "./controller";

function useInterview(controller: InterviewController) {
  return useSyncExternalStore(
    controller.subscribe,
    controller.snapshot,
    controller.snapshot,
  );
}

export function DeviceCheckView({
  controller,
  onStarted,
  onPreview,
  onRestart,
  simulated = false,
}: {
  controller: InterviewController;
  onStarted: () => void;
  onPreview: () => void;
  onRestart?: () => void;
  simulated?: boolean;
}) {
  const state = useInterview(controller);
  const terminal = state.stage === "ended" || state.stage === "error";
  const unavailable = state.stage === "unavailable" || terminal;
  const starting = state.stage === "starting";
  const mounted = useRef(false);
  const pendingStart = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (pendingStart.current) void controller.dispose();
    };
  }, [controller]);
  return (
    <section className="content-page device-check-page">
      <p className="eyebrow">Device check</p>
      <h1 id="page-title" tabIndex={-1}>
        Check your audio.
      </h1>
      <p className="page-intro">
        Find a quiet space. Use headphones and a reliable connection if you can.
      </p>
      <div className="device-check-grid">
        <div className="device-check-card">
          <span className="device-number" aria-hidden="true">
            01
          </span>
          <h2>Microphone and sound</h2>
          <p>
            {simulated
              ? "This demo simulates microphone and speaker readiness. No device permission is requested and no speech is captured."
              : "Your browser asks for microphone access when you start. You can type an answer if your microphone is unavailable."}
          </p>
        </div>
        <div className="device-check-card">
          <span className="device-number" aria-hidden="true">
            02
          </span>
          <h2>Audio-only interview</h2>
          <p>
            Your camera stays off. Dr. Morgan’s captions are on so you can
            follow the conversation.
          </p>
        </div>
      </div>
      {unavailable ? (
        <div className="notice" role="status">
          <p>
            {terminal
              ? "This interview connection has closed. Start a new setup to continue."
              : "Interview start is not available yet. Approved setup and signed-in access must be ready before you begin."}
          </p>
        </div>
      ) : (
        <p className="device-consent">
          {simulated
            ? "Start opens the simulated interview. Captions and responses are fixed demonstration events."
            : "Start enables interview sound. You choose whether to enable your microphone; typing remains available."}
        </p>
      )}
      {state.error && (
        <p className="interview-error" role="alert">
          {state.error}
        </p>
      )}
      <div className="device-actions">
        <button
          className="button"
          disabled={unavailable || starting}
          onClick={(event) => {
            pendingStart.current = true;
            void controller.start(event.nativeEvent).then((started) => {
              pendingStart.current = false;
              if (mounted.current && started) onStarted();
            });
          }}
        >
          {starting ? "Preparing your interview…" : "Start interview"}
        </button>
        {terminal && onRestart && (
          <button className="button button-outline" onClick={onRestart}>
            Return to setup
          </button>
        )}
        {unavailable && !terminal && (
          <button className="button button-outline" onClick={onPreview}>
            View the interview room
          </button>
        )}
      </div>
      <p className="interview-footnote">
        Dr. Morgan is an AI interviewer. This is practice, not a prediction of a
        residency match.
      </p>
    </section>
  );
}

export function InterviewView({
  controller,
  onBack,
  simulated = false,
}: {
  controller: InterviewController;
  onBack: () => void;
  simulated?: boolean;
}) {
  const state = useInterview(controller);
  const [interviewerCaptions, setInterviewerCaptions] = useState(true);
  const [studentCaptions, setStudentCaptions] = useState(false);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [characters, setCharacters] = useState(0);
  const answer = useRef<HTMLTextAreaElement>(null);
  const endButton = useRef<HTMLButtonElement>(null);
  const dialog = useRef<HTMLDialogElement>(null);
  const lifetime = useRef(0);
  useEffect(() => {
    const generation = ++lifetime.current;
    const leave = () => {
      const stage = controller.snapshot().stage;
      if (
        lifetime.current === generation &&
        stage !== "unavailable" &&
        stage !== "ready"
      )
        void controller.dispose();
    };
    // A route departure owns capture cleanup; Strict Mode's effect replay does not.
    return () => queueMicrotask(leave);
  }, [controller]);
  const active = state.stage === "active";
  const ended = state.stage === "ended";
  const unavailable = state.stage === "unavailable" || state.stage === "ready";
  const disabled = !active || !!state.pending;
  const paused = state.status?.paused ?? false;
  const muted = state.status?.muted ?? false;
  const elapsed = Math.floor(state.status?.elapsedSec ?? 0);
  const elapsedLabel =
    String(Math.floor(elapsed / 60)).padStart(2, "0") +
    ":" +
    String(elapsed % 60).padStart(2, "0");
  const activity = ended
    ? "Interview ended"
    : state.stage === "error"
      ? "Connection closed"
      : unavailable
        ? "Ready when you are"
        : state.stage === "reconnecting"
          ? "Reconnecting"
          : state.stage === "waiting" || state.stage === "starting"
            ? "Connecting"
            : paused
              ? "Paused"
              : state.status?.activity === "speaking"
                ? "Dr. Morgan is speaking"
                : state.status?.activity === "thinking"
                  ? "Dr. Morgan is thinking"
                  : "Listening to you";

  useEffect(() => {
    const current = dialog.current;
    if (!current) return;
    if (confirmEnd && !ended && !current.open) current.showModal();
    else if ((!confirmEnd || ended) && current.open) current.close();
  }, [confirmEnd, ended]);

  async function submit(event: FormEvent): Promise<void> {
    event.preventDefault();
    const field = answer.current;
    if (!field) return;
    const sent = await controller.sendAnswer(field.value);
    if (sent && answer.current === field) {
      field.value = "";
      setCharacters(0);
      field.focus();
    }
  }

  function cancelEnd(): void {
    setConfirmEnd(false);
    endButton.current?.focus();
  }

  return (
    <section className="interview-page" aria-label="Interview with Dr. Morgan">
      <div className="interview-heading">
        <div>
          <p className="eyebrow">Practice session</p>
          <h1 id="page-title" tabIndex={-1}>
            Interview with Dr. Morgan
          </h1>
        </div>
        <div className="interview-clock">
          <span>Elapsed time</span>
          <output aria-label="Elapsed interview time">{elapsedLabel}</output>
        </div>
      </div>
      {unavailable && (
        <div className="notice" role="status">
          <p>
            No interview is running. Complete approved setup and access before
            starting.
          </p>
        </div>
      )}
      <div className="interview-workspace">
        <aside className="interviewer-card" aria-label="AI interviewer">
          <div className="interviewer-still" aria-hidden="true">
            <span>DM</span>
          </div>
          <h2>Dr. Morgan</h2>
          <p className="ai-label">AI interviewer</p>
          <p className="interview-activity" role="status">
            <span className="activity-dot" aria-hidden="true" />
            {simulated && active ? "Simulated interview activity" : activity}
          </p>
          <p className="audio-only-note">
            {simulated
              ? "Demonstration · no recording"
              : "Audio-only conversation"}
            <br />
            Your camera is off
          </p>
        </aside>
        <div className="conversation-panel">
          <div className="caption-heading">
            <h2>Conversation</h2>
            <span>Captions</span>
          </div>
          <fieldset className="caption-toggles">
            <legend className="visually-hidden">Caption preferences</legend>
            <label>
              <input
                type="checkbox"
                checked={interviewerCaptions}
                onChange={(event) =>
                  setInterviewerCaptions(event.target.checked)
                }
              />
              Dr. Morgan’s captions
            </label>
            <label>
              <input
                type="checkbox"
                checked={studentCaptions}
                onChange={(event) => setStudentCaptions(event.target.checked)}
              />
              My captions
            </label>
          </fieldset>
          <div
            className="caption-area"
            aria-live="polite"
            aria-relevant="additions text"
          >
            {interviewerCaptions && state.caption ? (
              <div className="caption-utterance">
                <span>Dr. Morgan</span>
                <p>{state.caption.text}</p>
              </div>
            ) : (
              <p className="caption-placeholder">
                {ended
                  ? "Your conversation is complete."
                  : !interviewerCaptions
                    ? "Dr. Morgan’s captions are hidden."
                    : simulated
                      ? "Simulated captions will appear here."
                      : "Dr. Morgan’s spoken words will appear here."}
              </p>
            )}
            {studentCaptions && state.ownCaption && (
              <div className="caption-utterance own-caption">
                <span>You{state.ownCaption.typed ? " · typed" : ""}</span>
                <p>{state.ownCaption.text}</p>
              </div>
            )}
          </div>
          {!ended && !unavailable && (
            <form
              className="typed-answer"
              onSubmit={(event) => {
                void submit(event);
              }}
            >
              <label htmlFor="typed-answer">Type your answer</label>
              <p id="typed-help">
                {simulated
                  ? "Type a fictional answer to explore the controls. Responses are simulated captions; there is no spoken AI response."
                  : "Use this if your microphone is unavailable. Dr. Morgan will still speak."}
              </p>
              <textarea
                id="typed-answer"
                ref={answer}
                aria-describedby="typed-help typed-count"
                maxLength={4000}
                rows={4}
                autoComplete="off"
                spellCheck={false}
                disabled={!active || paused || state.typedPending}
                onInput={(event) =>
                  setCharacters(event.currentTarget.value.length)
                }
              />
              <div className="typed-actions">
                <span id="typed-count">
                  {characters.toLocaleString()} / 4,000
                </span>
                <button
                  className="button"
                  disabled={
                    !active || paused || state.typedPending || characters === 0
                  }
                >
                  {state.typedPending ? "Waiting for response…" : "Send answer"}
                </button>
              </div>
            </form>
          )}
        </div>
      </div>
      {state.error && (
        <p className="interview-error" role="alert">
          {state.error}
        </p>
      )}
      {state.notice && (
        <p className="interview-feedback" role="status">
          {state.notice}
        </p>
      )}
      {ended ? (
        <div className="ended-panel">
          <h2
            tabIndex={-1}
            ref={(node) => {
              node?.focus();
            }}
          >
            Thank you for practicing.
          </h2>
          <p>Your interview has ended. Feedback is not available yet.</p>
          <button className="button button-outline" onClick={onBack}>
            Return to setup
          </button>
        </div>
      ) : (
        <div className="interview-controls" aria-label="Interview controls">
          <button
            className="button button-outline"
            disabled={disabled}
            onClick={() => {
              void controller.control(paused ? "mw.resume" : "mw.pause");
            }}
          >
            {state.pending === "mw.pause"
              ? "Pausing…"
              : state.pending === "mw.resume"
                ? "Resuming…"
                : paused
                  ? "Resume interview"
                  : "Pause interview"}
          </button>
          <button
            className="button button-outline"
            disabled={disabled}
            aria-pressed={muted}
            onClick={() => {
              void controller.control(muted ? "mw.unmute" : "mw.mute");
            }}
          >
            {state.pending === "mw.mute" || state.pending === "mw.unmute"
              ? "Updating microphone…"
              : muted
                ? "Unmute microphone"
                : "Mute microphone"}
          </button>
          {!unavailable &&
            (state.microphone?.status !== "active" || !state.audioReady) && (
              <button
                className="button button-outline"
                disabled={state.stage === "starting" || state.stage === "error"}
                onClick={(event) => {
                  void controller.enableMicrophone(event.nativeEvent);
                }}
              >
                Enable microphone / audio
              </button>
            )}
          <button
            ref={endButton}
            className="button button-end"
            disabled={disabled}
            onClick={() => setConfirmEnd(true)}
          >
            End interview
          </button>
        </div>
      )}
      {!ended && state.microphone?.muted && (
        <p className="interview-footnote">Your microphone is locally muted.</p>
      )}
      {unavailable && (
        <button className="text-button" onClick={onBack}>
          Return to device check
        </button>
      )}
      <dialog
        ref={dialog}
        className="end-dialog"
        aria-labelledby="end-title"
        aria-describedby="end-description"
        onCancel={(event) => {
          event.preventDefault();
          cancelEnd();
        }}
      >
        <h2 id="end-title">End your interview?</h2>
        <p id="end-description">
          This finishes the conversation. You will not be able to resume it.
        </p>
        <div className="dialog-actions">
          <button className="button button-outline" onClick={cancelEnd}>
            Keep practicing
          </button>
          <button
            className="button button-end"
            onClick={() => {
              setConfirmEnd(false);
              void controller.control("mw.end", true);
            }}
          >
            Yes, end interview
          </button>
        </div>
      </dialog>
    </section>
  );
}
