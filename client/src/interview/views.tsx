import {
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
  type ReactNode,
} from "react";

import { CameraDeviceCheck, CameraInterviewTile } from "../camera/CameraPanel";
import type { InterviewController } from "./controller";
import { DeviceTests, type DeviceTestsHandle } from "./DeviceTests";
import { VoicePresence } from "../ui/VoicePresence";
import { ReportView } from "../report/ReportView";
import { PostReportSurvey } from "../surveys";
import type { ReportOptions } from "../report/model";
import "./studio.css";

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
  summary,
}: {
  controller: InterviewController;
  summary?: ReactNode;
  onStarted: () => void;
  onPreview: () => void;
  onRestart?: () => void;
  simulated?: boolean;
}) {
  const state = useInterview(controller);
  const terminal = state.stage === "ended" || state.stage === "error";
  const unavailable = state.stage === "unavailable" || terminal;
  const starting = state.stage === "starting";
  const testRef = useRef<DeviceTestsHandle>(null);
  const mounted = useRef(false);
  const pendingStart = useRef(false);
  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
      if (pendingStart.current) void controller.dispose();
    };
  }, [controller]);
  function join(event: Event, mode: "microphone" | "text") {
    if (pendingStart.current) return;
    pendingStart.current = true;
    testRef.current?.stop();
    void controller.start(event, mode).then((started) => {
      pendingStart.current = false;
      if (mounted.current && started) onStarted();
    });
  }

  return (
    <section className="content-page device-check-page device-check-studio">
      <div className="device-studio-intro">
        <div>
          <p className="eyebrow">One more moment, then you’re in</p>
          <h1 id="page-title" tabIndex={-1}>
            Check your audio.
          </h1>
          <p className="page-intro">
            Find a quiet space. Use headphones and a reliable connection if you
            can.
          </p>
        </div>
        <div className="device-presence-preview" aria-hidden="true">
          <VoicePresence activity="idle" ambient />
        </div>
      </div>
      {summary}
      <div className="device-check-grid">
        {!simulated && <DeviceTests testRef={testRef} />}
        <div className="device-check-card">
          <span className="device-number" aria-hidden="true">
            01
          </span>
          <h2>Microphone and sound</h2>
          <p>
            {simulated
              ? "This demo simulates microphone and speaker readiness. No device permission is requested and no speech is captured."
              : "Join with your microphone to answer aloud, or join by typing. Typing leaves your microphone off."}
          </p>
        </div>
        <div className="device-check-card">
          <span className="device-number" aria-hidden="true">
            02
          </span>
          <h2>Audio-only interview</h2>
          <p>
            {controller.camera
              ? "Only your microphone is sent to the interview; your camera is never sent. Dr. Morgan’s captions are on so you can follow the conversation."
              : "Your camera stays off. Dr. Morgan’s captions are on so you can follow the conversation."}
          </p>
        </div>
        {controller.camera && !simulated && (
          <CameraDeviceCheck camera={controller.camera} />
        )}
      </div>
      {unavailable ? (
        <div className="notice" role="status">
          <p>
            {terminal
              ? "This interview connection has closed. Start a new setup to continue."
              : "Interview start is not available yet. Approved setup and signed-in access must be ready before you begin."}
          </p>
        </div>
      ) : simulated ? (
        <p className="device-consent">
          Start opens the simulated interview. Captions and responses are fixed
          demonstration events.
        </p>
      ) : null}
      {state.error && (
        <p className="interview-error" role="alert">
          {state.error}
        </p>
      )}
      <div className="device-actions">
        <button
          className="button"
          disabled={unavailable || starting}
          onClick={(event) =>
            join(event.nativeEvent, simulated ? "text" : "microphone")
          }
        >
          {starting
            ? "Preparing your interview…"
            : simulated
              ? "Start interview"
              : "Join with microphone"}
        </button>
        {!simulated && (
          <button
            className="button button-outline"
            disabled={unavailable || starting}
            onClick={(event) => join(event.nativeEvent, "text")}
          >
            Join by typing
          </button>
        )}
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
  reportOptions,
  showSurvey = false,
}: {
  controller: InterviewController;
  onBack: () => void;
  simulated?: boolean;
  reportOptions?: ReportOptions;
  /** The optional post-report survey (FR-51), production journey only. */
  showSurvey?: boolean;
}) {
  const state = useInterview(controller);
  const [interviewerCaptions, setInterviewerCaptions] = useState(true);
  const [studentCaptions, setStudentCaptions] = useState(false);
  const [confirmEnd, setConfirmEnd] = useState(false);
  const [characters, setCharacters] = useState(0);
  const [showTyping, setShowTyping] = useState(false);
  const [showCaptionSettings, setShowCaptionSettings] = useState(true);
  const typeButton = useRef<HTMLButtonElement>(null);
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
  const mic = state.microphone;
  const micActive = simulated || mic?.status === "active";
  const micMuted = muted || !!mic?.muted;
  const microphoneState =
    mic?.status === "requesting"
      ? "Waiting for microphone permission"
      : mic?.status === "publishing"
        ? "Connecting microphone"
        : mic?.status === "reconnecting"
          ? "Reconnecting microphone"
          : null;
  const typedFallback = active && !simulated && !micActive;
  const typingOpen = showTyping || typedFallback;
  const presenceActivity =
    ended || state.stage === "error"
      ? "ended"
      : unavailable
        ? "idle"
        : state.stage === "reconnecting"
          ? "reconnecting"
          : state.stage === "waiting" || state.stage === "starting"
            ? "connecting"
            : paused
              ? "paused"
              : state.status?.activity === "listening" &&
                  (!micActive || micMuted)
                ? "idle"
                : (state.status?.activity ?? "idle");
  const elapsed = Math.floor(state.status?.elapsedSec ?? 0);
  const elapsedLabel =
    String(Math.floor(elapsed / 60)).padStart(2, "0") +
    ":" +
    String(elapsed % 60).padStart(2, "0");
  const activity = {
    ended: ended ? "Interview ended" : "Connection closed",
    idle: unavailable
      ? "Ready when you are"
      : (microphoneState ??
        (micMuted ? "Microphone muted" : "Ready for a typed answer")),
    reconnecting: "Reconnecting",
    connecting: "Connecting",
    paused: "Paused",
    speaking: "Dr. Morgan is speaking",
    thinking: "Dr. Morgan is thinking",
    listening: "Listening to you",
  }[presenceActivity];

  const focusTyping =
    showTyping || (typedFallback && !microphoneState && !paused);
  useEffect(() => {
    if (focusTyping) {
      answer.current?.focus({ preventScroll: true });
      answer.current?.scrollIntoView?.({ block: "center" });
    }
  }, [focusTyping]);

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

  if (ended && controller.reports) {
    return (
      <>
        <div className="studio-ended-panel">
          <h2
            tabIndex={-1}
            ref={(node) => {
              node?.focus();
            }}
          >
            Thank you for practicing.
          </h2>
          <p className="studio-activity" role="status">
            Interview ended
          </p>
        </div>
        <ReportView
          controller={controller.reports}
          options={
            reportOptions && controller.camera
              ? { ...reportOptions, camera: controller.camera.totals() }
              : reportOptions
          }
        />
        {showSurvey && state.status && (
          <PostReportSurvey interviewId={state.status.interviewId} />
        )}
        <button className="button button-outline" onClick={onBack}>
          Leave report and return to setup
        </button>
      </>
    );
  }

  return (
    <section
      className="interview-page studio-room"
      aria-label="Interview with Dr. Morgan"
    >
      <div className="studio-heading">
        <div>
          <p className="eyebrow">Your practice room</p>
          <h1 id="page-title" tabIndex={-1}>
            Interview with Dr. Morgan
          </h1>
        </div>
        <div className="studio-clock">
          <span>Elapsed time</span>
          <output aria-label="Elapsed interview time">{elapsedLabel}</output>
        </div>
      </div>
      {!ended && (
        <div
          className="studio-dock"
          role="group"
          aria-label="Interview controls"
        >
          <button
            className="studio-control"
            disabled={disabled}
            aria-label={
              state.pending === "mw.pause"
                ? "Pausing…"
                : state.pending === "mw.resume"
                  ? "Resuming…"
                  : paused
                    ? "Resume interview"
                    : "Pause interview"
            }
            onClick={(event) => {
              // A resume tap is the trusted gesture that may restart the camera.
              if (paused) void controller.camera?.resume(event.nativeEvent);
              void controller.control(paused ? "mw.resume" : "mw.pause");
            }}
          >
            <StudioIcon kind={paused ? "play" : "pause"} />
            <span>
              {state.pending === "mw.pause"
                ? "Pausing…"
                : state.pending === "mw.resume"
                  ? "Resuming…"
                  : paused
                    ? "Resume"
                    : "Pause"}
            </span>
          </button>
          {micActive || !active ? (
            <button
              className="studio-control"
              disabled={disabled}
              aria-pressed={micMuted}
              aria-label={
                state.pending === "mw.mute" || state.pending === "mw.unmute"
                  ? "Updating microphone…"
                  : muted
                    ? "Unmute microphone"
                    : "Mute microphone"
              }
              onClick={() => {
                void controller.control(muted ? "mw.unmute" : "mw.mute");
              }}
            >
              <StudioIcon kind="microphone" />
              <span>
                {state.pending === "mw.mute" || state.pending === "mw.unmute"
                  ? "Updating microphone…"
                  : muted
                    ? "Unmute"
                    : "Mute mic"}
              </span>
            </button>
          ) : (
            <button
              className="studio-control"
              disabled={disabled || paused || !!microphoneState}
              onClick={(event) =>
                void controller.enableMicrophone(event.nativeEvent)
              }
            >
              <StudioIcon kind="microphone" />
              <span>{microphoneState ?? "Enable microphone"}</span>
            </button>
          )}
          <button
            className="studio-control"
            aria-expanded={showCaptionSettings}
            aria-controls="studio-caption-settings"
            onClick={() => setShowCaptionSettings(!showCaptionSettings)}
          >
            <StudioIcon kind="captions" />
            <span>Captions</span>
          </button>
          {!unavailable && (
            <button
              ref={typeButton}
              className="studio-control"
              aria-label="Type your answer"
              aria-expanded={typingOpen}
              aria-controls="studio-typed-composer"
              disabled={state.stage === "error"}
              onClick={() => {
                setShowTyping(true);
                answer.current?.focus();
              }}
            >
              <StudioIcon kind="type" />
              <span>Type</span>
            </button>
          )}
          <button
            ref={endButton}
            className="studio-control studio-end-control"
            disabled={disabled}
            aria-label="End interview"
            onClick={() => setConfirmEnd(true)}
          >
            <StudioIcon kind="end" />
            <span>End</span>
          </button>
        </div>
      )}
      {unavailable && (
        <div className="studio-notice" role="status">
          No interview is running. Complete approved setup and access before
          starting.
        </div>
      )}
      {!simulated &&
        (active || state.stage === "waiting") &&
        !state.audioReady && (
          <div className="studio-device-recovery">
            <p>
              Interview sound is off. Follow the captions or enable sound to
              hear Dr. Morgan.
            </p>
            <button
              className="studio-text-button"
              onClick={() => void controller.enableSound()}
            >
              Enable sound
            </button>
          </div>
        )}
      <div className="studio-stage">
        <aside className="studio-presence" aria-label="AI interviewer">
          <span className="studio-session-label">
            {simulated ? "Synthetic demonstration" : "Audio-only practice"}
          </span>
          <VoicePresence activity={presenceActivity} className="studio-voice" />
          <h2>Dr. Morgan</h2>
          <p className="studio-ai-label">AI interviewer</p>
          <p className="studio-activity" role="status">
            <span aria-hidden="true" className="studio-status-dot" />
            {simulated && active && !paused
              ? `Simulated · ${activity}`
              : activity}
          </p>
          <p className="studio-privacy-note">
            {simulated
              ? "Demonstration · no recording"
              : "Audio-only conversation"}
            <br />
            {controller.camera
              ? "Your camera is never sent"
              : "Your camera is off"}
          </p>
          {controller.camera && !simulated && (
            <CameraInterviewTile camera={controller.camera} />
          )}
        </aside>
        <div className="studio-conversation">
          <div className="studio-caption-heading">
            <h2>Conversation</h2>
            <span>One answer at a time.</span>
          </div>
          <fieldset
            id="studio-caption-settings"
            className="studio-caption-settings"
            hidden={!showCaptionSettings}
          >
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
            className="caption-area studio-caption-area"
            aria-live="polite"
            aria-relevant="additions text"
          >
            {interviewerCaptions && state.caption ? (
              <div className="studio-utterance">
                <span>Dr. Morgan</span>
                <p>{state.caption.text}</p>
              </div>
            ) : (
              <p className="studio-caption-placeholder">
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
              <div className="studio-utterance studio-own-caption">
                <span>You{state.ownCaption.typed ? " · typed" : ""}</span>
                <p>{state.ownCaption.text}</p>
              </div>
            )}
          </div>
          {!ended && !unavailable && (
            <form
              className="studio-composer"
              id="studio-typed-composer"
              hidden={!typingOpen}
              onSubmit={(event) => {
                void submit(event);
              }}
            >
              <div className="studio-composer-heading">
                <label htmlFor="typed-answer">Type your answer</label>
                {!typedFallback && (
                  <button
                    type="button"
                    className="studio-text-button"
                    onClick={() => {
                      setShowTyping(false);
                      typeButton.current?.focus();
                    }}
                  >
                    Hide typing
                  </button>
                )}
              </div>
              <p id="typed-help">
                {simulated
                  ? "Type a fictional answer to explore the controls. Responses are simulated captions; there is no spoken AI response."
                  : "Send a written answer to Dr. Morgan."}
              </p>
              <textarea
                id="typed-answer"
                ref={answer}
                aria-describedby="typed-help typed-count"
                maxLength={4000}
                rows={3}
                autoComplete="off"
                spellCheck={false}
                disabled={!active || paused || state.typedPending}
                onInput={(event) => {
                  setShowTyping(true);
                  setCharacters(event.currentTarget.value.length);
                }}
              />
              <div className="studio-typed-actions">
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
        <p className="studio-error" role="alert">
          {state.error}
        </p>
      )}
      {state.notice && (
        <p className="studio-feedback" role="status">
          {state.notice}
        </p>
      )}
      {ended && (
        <div className="studio-ended-panel">
          <h2
            tabIndex={-1}
            ref={(node) => {
              node?.focus();
            }}
          >
            Thank you for practicing.
          </h2>
          <p>Your interview has ended. Feedback is not available yet.</p>
          <button className="button" onClick={onBack}>
            Return to setup
          </button>
        </div>
      )}
      {unavailable && (
        <button className="studio-text-button" onClick={onBack}>
          Return to device check
        </button>
      )}
      <dialog
        ref={dialog}
        className="studio-end-dialog"
        aria-labelledby="end-title"
        aria-describedby="end-description"
        onCancel={(event) => {
          event.preventDefault();
          cancelEnd();
        }}
      >
        <p className="eyebrow">Before you leave</p>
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

function StudioIcon({
  kind,
}: {
  kind: "play" | "pause" | "microphone" | "captions" | "type" | "end";
}) {
  const paths = {
    play: "m8 5 11 7-11 7Z",
    pause: "M8 5v14M16 5v14",
    microphone:
      "M9 5a3 3 0 0 1 6 0v7a3 3 0 0 1-6 0ZM5 10v2a7 7 0 0 0 14 0v-2M12 19v3m-4 0h8",
    captions: "M4 5h16v14H4ZM8 10h2m4 0h2m-8 4h2m4 0h2",
    type: "M4 6h16v13H4Zm3 4h1m3 0h1m3 0h1M7 14h10",
    end: "M7 7h10v10H7Z",
  };
  return (
    <svg
      viewBox="0 0 24 24"
      width="22"
      height="22"
      fill="none"
      stroke="currentColor"
      strokeWidth="1.7"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
      focusable="false"
    >
      <path d={paths[kind]} />
    </svg>
  );
}
