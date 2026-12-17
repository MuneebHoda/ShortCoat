import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type FormEvent,
} from "react";
import { useLocation, useNavigate } from "react-router";
import type { PublicConfig } from "../config/client";
import { createCameraPresence } from "../camera/presence";
import { comingSoonOptions, type ComingSoonSpecialty } from "./options";
import { createConfidenceStartClient } from "../surveys/confidence-start";
import type { Rating } from "../surveys/api";
import {
  createInterviewController,
  type InterviewController,
} from "../interview/controller";
import type { StartRequest } from "../interview/protocol";
import { DeviceCheckView, InterviewView } from "../interview/views";
import { createSetupController } from "./controller";
import type { SetupClient, SetupConfiguration } from "./api";
import {
  PreferenceFlow,
  SessionSummary,
  SetupProgress,
} from "./PreferenceFlow";
import { DocumentCard } from "./DocumentCard";
import "./journey.css";

export type InterviewFactory = (request: StartRequest) => InterviewController;
const initial: SetupConfiguration = {
  specialty: "internal-medicine",
  applicantType: "us_md",
  programType: "university",
  styles: ["traditional", "behavioral", "situational_ethics"],
  targetMinutes: 15,
};
const labels: Record<string, string> = {
  education: "Education",
  experiences: "Experience",
  research: "Research",
  awards: "Awards",
  skillsAndLanguages: "Skills and languages",
  interests: "Interests",
  gapsOrTransitions: "Gaps and transitions",
  talkingPoints: "Talking points",
  publicationsCount: "Publications",
  presentationsCount: "Presentations",
  topics: "Research topics",
};
function describe(value: unknown): string {
  if (typeof value === "string" || typeof value === "number")
    return String(value);
  if (Array.isArray(value)) return value.map(describe).join(" · ");
  if (value && typeof value === "object")
    return Object.entries(value)
      .filter(([key]) => key !== "id" && key !== "category")
      .map(([, item]) => describe(item))
      .filter(Boolean)
      .join(" · ");
  return "";
}
function atPath(value: unknown, path: readonly (string | number)[]): unknown {
  let current = value;
  for (const part of path) {
    if (
      !current ||
      typeof current !== "object" ||
      !Object.hasOwn(current, part)
    )
      return undefined;
    current = (current as Record<string | number, unknown>)[part];
  }
  return current;
}

export function SetupJourney({
  config,
  client,
  interviewFactory,
  onUnauthorized,
  sampleStatement,
  onComingSoon,
  showSurvey = false,
}: {
  config: PublicConfig;
  client: SetupClient;
  interviewFactory?: InterviewFactory;
  onUnauthorized: () => void;
  sampleStatement?: string;
  /** Counts a coming-soon tap by its fixed specialty ID (#114). */
  onComingSoon?: (specialty: ComingSoonSpecialty) => void;
  /** Mount the optional post-report survey (production journey). */
  showSurvey?: boolean;
}) {
  const [tappedSoon, setTappedSoon] = useState<string>();
  const [controller] = useState(() => createSetupController(client));
  const state = useSyncExternalStore(controller.subscribe, controller.snapshot);
  const [draft, setDraft] = useState<SetupConfiguration>(initial);
  const [tailored, setTailored] = useState(false);
  // Per-interview opt-in (FR-14); off by default and only offered when the global
  // camera setting is on.
  const [camera, setCamera] = useState(false);
  const cameraOffered = config.features.eyeTrackingEnabled && !interviewFactory;
  const [cv, setCv] = useState<File>();
  const [statement, setStatement] = useState<File>();
  const firstStyle = useRef<HTMLInputElement>(null);
  const cvInput = useRef<HTMLInputElement>(null);
  const statementInput = useRef<HTMLInputElement>(null);
  const [text, setText] = useState("");
  const [styleError, setStyleError] = useState(false);
  const [confidence, setConfidence] = useState("");
  const [confidenceFailed, setConfidenceFailed] = useState(false);
  const [removingFact, setRemovingFact] = useState<string>();
  const [interview, setInterview] = useState<InterviewController>();
  const [hasStarted, setHasStarted] = useState(false);
  const standardSetup = useRef(false);
  const activeInterview = useRef<InterviewController | undefined>(undefined);
  const lifetime = useRef(0);
  const route = useNavigate();
  const { pathname, search } = useLocation();
  const demo =
    import.meta.env.DEV && new URLSearchParams(search).get("demo") === "1";
  const navigate = (path: string) => route(demo ? `${path}?demo=1` : path);
  const working = ["processing", "removing", "refreshing"].includes(
    state.phase,
  );
  const step =
    pathname === "/interview"
      ? 5
      : pathname.endsWith("device-check")
        ? 4
        : pathname.endsWith("cv-review")
          ? 3
          : pathname.endsWith("documents")
            ? 2
            : 1;
  useEffect(() => {
    const generation = ++lifetime.current;
    const finish = () => {
      if (lifetime.current === generation) {
        void controller.dispose();
        void activeInterview.current?.dispose();
      }
    };
    return () => queueMicrotask(finish);
  }, [controller]);
  useEffect(
    () =>
      controller.subscribe(() => {
        const error = controller.snapshot().error;
        if (error && ["unauthorized", "not_found", "expired"].includes(error)) {
          setDraft(initial);
          setTailored(false);
          setCamera(false);
          setCv(undefined);
          setStatement(undefined);
          setText("");
          setConfidence("");
          if (cvInput.current) cvInput.current.value = "";
          if (statementInput.current) statementInput.current.value = "";
          void activeInterview.current?.dispose();
          activeInterview.current = undefined;
          setInterview(undefined);
          setHasStarted(false);
          if (error === "unauthorized") onUnauthorized();
        }
      }),
    [controller, onUnauthorized],
  );
  useLayoutEffect(() => {
    document.getElementById("page-title")?.focus();
    return () => {
      if (controller.snapshot().phase === "processing") controller.cancel();
    };
  }, [controller, pathname]);

  function invalidate() {
    void controller.abandon();
    void activeInterview.current?.dispose();
    activeInterview.current = undefined;
    setInterview(undefined);
    setHasStarted(false);
  }
  function edit(patch: Partial<SetupConfiguration>) {
    setDraft((value) => ({ ...value, ...patch }));
    invalidate();
  }
  function preferences(event: FormEvent) {
    event.preventDefault();
    if (!draft.styles.length) {
      setStyleError(true);
      return;
    }
    navigate("/setup/documents");
  }
  async function prepareStandard() {
    if (controller.snapshot().phase === "processing") return;
    await controller.submit(draft, {});
    const { phase, review } = controller.snapshot();
    if (phase !== "ready" || !review) return;
    // Unexpected reviewable content must still pass through the review screen.
    if (!review.interviewReady || review.cvProfile || review.facts.length) {
      standardSetup.current = false;
      navigate("/setup/cv-review");
      return;
    }
    standardSetup.current = true;
    setCv(undefined);
    setStatement(undefined);
    setText("");
    device();
  }
  async function submit(event: FormEvent) {
    event.preventDefault();
    standardSetup.current = false;
    const documents = {
      ...(cv ? { cv } : {}),
      ...(statement ? { personalStatement: statement } : {}),
      ...(!statement && text.trim() ? { personalStatementText: text } : {}),
    };
    const pending = controller.submit(draft, documents);
    setCv(undefined);
    setStatement(undefined);
    if (cvInput.current) cvInput.current.value = "";
    if (statementInput.current) statementInput.current.value = "";
    setText("");
    await pending;
    if (controller.snapshot().phase === "ready") navigate("/setup/cv-review");
  }
  function device() {
    const request = controller.startRequest();
    if (!request) return;
    void activeInterview.current?.dispose();
    setConfidenceFailed(false);
    const rating = Number(confidence);
    const next = interviewFactory
      ? interviewFactory(request)
      : createInterviewController({
          ...(camera && cameraOffered
            ? { camera: createCameraPresence({ featureEnabled: true }) }
            : {}),
          startClient: createConfidenceStartClient(
            request,
            Number.isInteger(rating) && rating >= 1 && rating <= 5
              ? (rating as Rating)
              : null,
            () => setConfidenceFailed(true),
          ),
        });
    activeInterview.current = next;
    setInterview(next);
    setHasStarted(false);
    navigate("/setup/device-check");
  }
  function abandon() {
    setConfidenceFailed(false);
    setCv(undefined);
    setStatement(undefined);
    if (cvInput.current) cvInput.current.value = "";
    if (statementInput.current) statementInput.current.value = "";
    setText("");
    setDraft(initial);
    setTailored(false);
    setCamera(false);
    setConfidence("");
    void controller.abandon();
    void activeInterview.current?.dispose();
    activeInterview.current = undefined;
    setInterview(undefined);
    setHasStarted(false);
    navigate("/setup");
  }
  return (
    <div className="practice-journey">
      <SetupProgress step={step} />
      {confidenceFailed && (
        <p role="status" className="notice">
          Your optional confidence answer could not be saved. Your interview can
          continue.
        </p>
      )}
      {step === 1 && (
        <section className="journey-panel journey-preferences">
          <h1 id="page-title" tabIndex={-1}>
            Set up your interview
          </h1>
          <PreferenceFlow
            onSubmit={preferences}
            validateFormat={() => {
              if (!draft.styles.length) {
                setStyleError(true);
                firstStyle.current?.focus();
                return false;
              }
              return true;
            }}
            completionLabel="Continue to documents"
            onStandard={() => void prepareStandard()}
            busy={working}
            feedback={
              state.error && (
                <p role="alert" className="interview-error">
                  {setupMessage(state.error)}
                </p>
              )
            }
            // Coming-soon specialties follow the primary action, so how their
            // buttons wrap never pushes "Continue to format" off screen (#114).
            backgroundExtra={
              <fieldset className="coming-soon-specialties">
                <legend>Coming soon</legend>
                <div className="preference-segments">
                  {comingSoonOptions.map((item) => (
                    <button
                      key={item.id}
                      type="button"
                      className="button button-small button-outline"
                      aria-disabled="true"
                      onClick={() => {
                        setTappedSoon(item.name);
                        onComingSoon?.(item.id);
                      }}
                    >
                      {item.name}
                    </button>
                  ))}
                </div>
                {/* Empty until a tap, so it takes no space; the live region stays mounted. */}
                <p className="journey-hint coming-soon-status" role="status">
                  {tappedSoon
                    ? `${tappedSoon} is coming soon. Internal Medicine is available now.`
                    : ""}
                </p>
              </fieldset>
            }
            summary={
              <SessionSummary
                specialty={
                  config.specialties.find((item) => item.id === draft.specialty)
                    ?.name ?? "Internal Medicine"
                }
                styles={config.styles
                  .filter((item) => draft.styles.includes(item.id))
                  .map((item) => item.name)}
                minutes={draft.targetMinutes}
                confidence={confidence ? `${confidence} of 5` : ""}
                tailored={tailored}
                camera={camera && cameraOffered}
              />
            }
            background={
              <>
                <label>
                  Specialty
                  <select value={draft.specialty} onChange={() => undefined}>
                    {config.specialties
                      .filter(
                        (item) =>
                          item.id === "internal-medicine" &&
                          item.status === "active",
                      )
                      .map((item) => (
                        <option key={item.id} value={item.id}>
                          {item.name}
                        </option>
                      ))}
                  </select>
                </label>

                <fieldset>
                  <legend>Applicant type</legend>
                  <div className="preference-segments">
                    {(
                      [
                        ["us_md", "US MD"],
                        ["us_do", "US DO"],
                        ["img", "IMG"],
                      ] as const
                    ).map(([value, label]) => (
                      <label key={value}>
                        <input
                          type="radio"
                          name="applicantType"
                          value={value}
                          checked={draft.applicantType === value}
                          onChange={() => edit({ applicantType: value })}
                        />
                        <span>{label}</span>
                      </label>
                    ))}
                  </div>
                </fieldset>
                <label>
                  Program type
                  <select
                    value={draft.programType}
                    onChange={(event) =>
                      edit({
                        programType: event.target
                          .value as SetupConfiguration["programType"],
                      })
                    }
                  >
                    <option value="university">University</option>
                    <option value="university_affiliated_community">
                      University-affiliated community
                    </option>
                    <option value="community">Community</option>
                  </select>
                </label>
              </>
            }
            format={
              <>
                <fieldset>
                  <legend>Interview styles</legend>
                  <p className="journey-hint style-guidance">
                    Choose at least one.
                    <span aria-live="polite" aria-atomic="true">
                      {draft.styles.length} selected
                    </span>
                  </p>
                  <div className="journey-choices preference-style-choices">
                    {config.styles.map((style, index) => (
                      <label key={style.id}>
                        <input
                          type="checkbox"
                          aria-label={style.name}
                          ref={index === 0 ? firstStyle : undefined}
                          aria-invalid={styleError || undefined}
                          aria-describedby={`style-${style.id}-description${styleError ? " journey-style-error" : ""}`}
                          checked={draft.styles.includes(style.id)}
                          onChange={() => {
                            edit({
                              styles: draft.styles.includes(style.id)
                                ? draft.styles.filter((id) => id !== style.id)
                                : [...draft.styles, style.id],
                            });
                            setStyleError(false);
                          }}
                        />
                        <span>
                          <strong>{style.name}</strong>
                          <small id={`style-${style.id}-description`}>
                            {style.id === "traditional"
                              ? "Your story, motivation and goals"
                              : style.id === "behavioral"
                                ? "Experiences and how you respond"
                                : "Judgement in challenging situations"}
                          </small>
                        </span>
                      </label>
                    ))}
                  </div>
                  {styleError && (
                    <p role="alert" id="journey-style-error">
                      Choose at least one interview style.
                    </p>
                  )}
                </fieldset>
                <fieldset>
                  <legend>Interview length</legend>
                  <div className="preference-segments">
                    {config.targetMinutesOptions.map((minutes) => (
                      <label key={minutes}>
                        <input
                          type="radio"
                          name="minutes"
                          value={minutes}
                          checked={draft.targetMinutes === minutes}
                          onChange={() => edit({ targetMinutes: minutes })}
                        />
                        <span className="preference-duration-label">
                          <strong>{minutes}</strong> minutes
                        </span>
                      </label>
                    ))}
                  </div>
                </fieldset>
              </>
            }
            personalise={
              <>
                <label>
                  Interview confidence (optional)
                  <select
                    value={confidence}
                    onChange={(event) => setConfidence(event.target.value)}
                  >
                    <option value="">Leave unanswered</option>
                    {[1, 2, 3, 4, 5].map((level) => (
                      <option key={level} value={level}>
                        {level} of 5
                        {level === 1
                          ? " — Less confident"
                          : level === 5
                            ? " — More confident"
                            : ""}
                      </option>
                    ))}
                  </select>
                </label>
                <label className="journey-toggle">
                  <input
                    type="checkbox"
                    checked={tailored}
                    onChange={(event) => {
                      setTailored(event.target.checked);
                      if (!event.target.checked) {
                        const {
                          programName: _name,
                          programNotes: _notes,
                          ...rest
                        } = draft;
                        void _name;
                        void _notes;
                        setDraft(rest);
                        invalidate();
                      }
                    }}
                  />
                  Tailor to a specific program
                </label>
                {cameraOffered && (
                  <>
                    <label className="journey-toggle">
                      <input
                        type="checkbox"
                        checked={camera}
                        onChange={(event) => {
                          setCamera(event.target.checked);
                          invalidate();
                        }}
                      />
                      Camera feedback (optional)
                    </label>
                    <p className="journey-hint">
                      Off by default. If you turn it on, your camera is analyzed
                      only in your browser for presence tips such as eye
                      contact, steadiness and framing. Video never leaves your
                      device and the tips are never part of your score.
                    </p>
                  </>
                )}
                {tailored && (
                  <>
                    <label>
                      Program name
                      <input
                        required
                        maxLength={256}
                        value={draft.programName ?? ""}
                        onChange={(event) =>
                          edit({ programName: event.target.value })
                        }
                      />
                    </label>
                    <label>
                      Program notes (optional)
                      <textarea
                        maxLength={16000}
                        rows={4}
                        value={draft.programNotes ?? ""}
                        onChange={(event) =>
                          edit({ programNotes: event.target.value })
                        }
                      />
                    </label>
                    <p className="journey-hint">
                      Only facts you provide are used. Do not include patient
                      information.
                    </p>
                  </>
                )}
              </>
            }
          />
        </section>
      )}
      {step === 2 && (
        <section className="journey-panel">
          <p className="eyebrow">Optional documents</p>
          <h1 id="page-title" tabIndex={-1}>
            Add your experience
          </h1>
          <p className="page-intro">
            A CV or personal statement helps personalise questions. You can skip
            both.
          </p>
          {sampleStatement && (
            <div className="notice">
              <p>
                This demo uses a fixed fictional statement. Uploads and real
                applicant information are disabled.
              </p>
              <button
                className="button button-outline"
                type="button"
                onClick={() => {
                  invalidate();
                  setText(sampleStatement);
                }}
              >
                Use sample statement
              </button>
            </div>
          )}
          <form
            className="journey-form"
            onSubmit={(event) => void submit(event)}
          >
            <fieldset disabled={working}>
              <legend>Optional documents</legend>
              <p className="journey-hint">
                Your CV is shared with an AI model to personalize your questions
                and feedback. It is not stored after use. Your personal
                statement is handled the same way.
              </p>
              <div className="document-cards">
                <DocumentCard
                  title="Your CV"
                  label="CV (PDF or DOCX, up to 5 MiB)"
                  inputRef={cvInput}
                  file={cv}
                  disabled={working || !!sampleStatement}
                  removeLabel="Remove CV file"
                  onSelect={(file) => {
                    invalidate();
                    setCv(file);
                  }}
                />
                <DocumentCard
                  title="Personal statement"
                  label="Personal statement (PDF or DOCX, up to 5 MiB)"
                  inputRef={statementInput}
                  file={statement}
                  disabled={working || !!sampleStatement}
                  removeLabel="Remove statement file"
                  onSelect={(file) => {
                    invalidate();
                    setStatement(file);
                    if (file) setText("");
                  }}
                />
              </div>
              <label>
                Or paste your personal statement
                <textarea
                  rows={6}
                  value={text}
                  readOnly={!!sampleStatement}
                  disabled={!!statement}
                  onChange={(event) => {
                    invalidate();
                    setText(event.target.value);
                  }}
                />
              </label>
            </fieldset>
            {state.error && (
              <p role="alert" className="interview-error">
                {setupMessage(state.error)}
              </p>
            )}
            {working && <p role="status">Preparing your profile…</p>}
            <div className="journey-actions">
              <button className="button" disabled={working} type="submit">
                {cv || statement || text.trim()
                  ? "Review my profile"
                  : "Continue without documents"}
              </button>
              <button
                className="button button-outline"
                type="button"
                disabled={working}
                onClick={() => navigate("/setup")}
              >
                Back
              </button>
              {working && (
                <button
                  className="button button-outline"
                  type="button"
                  onClick={() => controller.cancel()}
                >
                  Cancel processing
                </button>
              )}
            </div>
            {!cv && !statement && !text.trim() && (
              <p className="journey-hint">
                Without documents, questions and feedback will be less personal.
              </p>
            )}
          </form>
        </section>
      )}
      {step === 3 && (
        <section className="journey-panel">
          <h1 id="page-title" tabIndex={-1}>
            Review your profile
          </h1>
          <p className="page-intro">
            Here’s what Dr. Morgan will know about you.
          </p>
          <p className="journey-hint">
            Removing an item excludes it and dependent details from the live
            interview. The report evaluator may still receive your original
            documents.
          </p>
          {state.review ? (
            <>
              {state.review.processingOutcome === "PARTIAL" && (
                <div className="notice" role="status">
                  <p>
                    Some CV information is ready for review. Your personalized
                    interview is not ready.
                  </p>
                  <p>
                    Review the supported facts below. Required interview content
                    is incomplete.
                  </p>
                  {state.review.notices.includes("talking_points_missing") && (
                    <p>At least three supported talking points are needed.</p>
                  )}
                  {state.review.notices.includes("questions_missing") && (
                    <p>
                      At least two supported personalized questions are needed.
                    </p>
                  )}
                </div>
              )}
              {state.review.notices.some((code) =>
                [
                  "facts_excluded",
                  "personalization_excluded",
                  "context_excluded",
                  "red_flag_unresolved",
                ].includes(code),
              ) && (
                <p role="status">
                  Some information could not be verified and was excluded from
                  your interview profile.
                </p>
              )}
              {state.review.cvProfile === null ? (
                <div className="notice">
                  <p>
                    No documents added. Your interview will use specialty-level
                    questions.
                  </p>
                </div>
              ) : (
                <div className="profile-groups" aria-busy={working}>
                  <p className="profile-overview">
                    {state.review.facts.length} profile items available for your
                    review. Review each section and remove anything you prefer
                    to leave out.
                  </p>
                  {Object.entries(labels)
                    .filter(([category]) =>
                      state.review?.facts.some(
                        (fact) => fact.path[0] === category,
                      ),
                    )
                    .map(([category, title]) => (
                      <section
                        className="profile-group"
                        key={category}
                        aria-label={title}
                      >
                        <h2>
                          {title}
                          <span>
                            {
                              state.review!.facts.filter(
                                (fact) => fact.path[0] === category,
                              ).length
                            }{" "}
                            items
                          </span>
                        </h2>
                        <ul className="profile-facts">
                          {state
                            .review!.facts.filter(
                              (fact) => fact.path[0] === category,
                            )
                            .map((fact) => (
                              <li key={fact.id}>
                                <div>
                                  <p>
                                    {describe(
                                      atPath(
                                        state.review?.cvProfile,
                                        fact.path,
                                      ),
                                    )}
                                  </p>
                                </div>
                                <button
                                  className="button button-outline"
                                  disabled={working}
                                  aria-label={`Remove ${describe(atPath(state.review?.cvProfile, fact.path))}`}
                                  onClick={() => {
                                    setRemovingFact(fact.id);
                                    void controller
                                      .remove([fact.id])
                                      .finally(() =>
                                        setRemovingFact(undefined),
                                      );
                                  }}
                                >
                                  {state.phase === "removing" &&
                                  removingFact === fact.id
                                    ? "Removing…"
                                    : "Remove"}
                                </button>
                              </li>
                            ))}
                        </ul>
                      </section>
                    ))}
                  {state.phase === "removing" && (
                    <p role="status">
                      Applying your removal and dependent updates…
                    </p>
                  )}
                  {state.phase === "refreshing" && (
                    <p role="status">Refreshing your confirmed profile…</p>
                  )}
                </div>
              )}
              {state.review.removedFactIds.length > 0 && (
                <p role="status">
                  Your removals have been applied to the interview context.
                </p>
              )}
              {state.error && (
                <p role="alert" className="interview-error">
                  {setupMessage(state.error)}
                </p>
              )}
              <div className="journey-actions">
                <button
                  className="button"
                  disabled={
                    state.phase !== "ready" || !state.review.interviewReady
                  }
                  onClick={device}
                >
                  Continue to device check
                </button>
                <button
                  className="button button-outline"
                  disabled={working}
                  onClick={() => void controller.refresh()}
                >
                  Refresh profile
                </button>
                <button
                  className="button button-outline"
                  disabled={working}
                  onClick={() => navigate("/setup/documents")}
                >
                  Replace documents
                </button>
              </div>
            </>
          ) : (
            <>
              <p role="status">
                Your setup is no longer available. Start again to create a new
                one.
              </p>
              <button className="button" onClick={abandon}>
                Return to setup
              </button>
            </>
          )}
        </section>
      )}
      {step === 4 &&
        (interview &&
        !hasStarted &&
        !["ended", "error"].includes(interview.snapshot().stage) ? (
          <>
            <DeviceCheckView
              controller={interview}
              summary={
                <SessionSummary
                  showPresence={false}
                  specialty={
                    config.specialties.find(
                      (item) => item.id === draft.specialty,
                    )?.name ?? "Internal Medicine"
                  }
                  styles={config.styles
                    .filter((item) => draft.styles.includes(item.id))
                    .map((item) => item.name)}
                  minutes={draft.targetMinutes}
                  confidence={confidence ? `${confidence} of 5` : ""}
                  tailored={tailored}
                  camera={camera && cameraOffered}
                />
              }
              onRestart={abandon}
              simulated={!!sampleStatement}
              onStarted={() => {
                setHasStarted(true);
                void controller.abandon();
                setDraft(initial);
                setTailored(false);
                navigate("/interview");
              }}
              onPreview={() => undefined}
            />
            <button
              className="button button-outline"
              onClick={() => {
                void activeInterview.current?.dispose();
                setInterview(undefined);
                navigate(standardSetup.current ? "/setup" : "/setup/cv-review");
              }}
            >
              {standardSetup.current ? "Back to setup" : "Back to profile"}
            </button>
          </>
        ) : (
          <section className="journey-panel">
            <h1 id="page-title" tabIndex={-1}>
              Complete your setup first
            </h1>
            <button className="button" onClick={abandon}>
              Return to setup
            </button>
          </section>
        ))}
      {step === 5 &&
        (interview ? (
          <InterviewView
            controller={interview}
            onBack={abandon}
            showSurvey={showSurvey}
            simulated={!!sampleStatement}
            reportOptions={{
              specialty:
                config.specialties.find((item) => item.id === draft.specialty)
                  ?.name ?? "Interview",
              features: config.features,
            }}
          />
        ) : (
          <section className="journey-panel">
            <h1 id="page-title" tabIndex={-1}>
              No interview is running
            </h1>
            <button className="button" onClick={abandon}>
              Return to setup
            </button>
          </section>
        ))}
      {step < 5 && (
        <button className="journey-abandon" onClick={abandon}>
          Clear setup and start again
        </button>
      )}
    </div>
  );
}

function setupMessage(code: string): string {
  const messages: Record<string, string> = {
    unauthorized: "Your session has ended. Sign in again.",
    file_too_large: "Each document must be 5 MiB or smaller.",
    unsupported_format: "Choose a PDF or DOCX file.",
    empty_file:
      "That document is empty. Choose another file or continue without it.",
    insufficient_text:
      "We couldn’t extract enough text. Try a text-based document or paste your statement.",
    not_found: "Your setup expired or was replaced. Please start again.",
    expired: "Your setup expired. Please start again.",
    invalid_request: "Check your setup and documents, then try again.",
    invalid_profile:
      "We couldn’t prepare a valid profile. Try again or continue without documents.",
    planner_disabled:
      "Document planning is not enabled. Continue without documents or contact the pilot team.",
    planner_timeout:
      "Document planning took too long. Try again or continue without documents.",
    planner_failed:
      "The planning service could not complete this request. Try again or continue without documents.",
    unavailable:
      "Profile preparation is unavailable. Try again or continue without documents.",
    timeout: "Profile preparation took too long. Please try again.",
    busy: "Profile preparation is busy. Please try again shortly.",
  };
  return (
    messages[code] ?? "We couldn’t complete that request. Please try again."
  );
}
