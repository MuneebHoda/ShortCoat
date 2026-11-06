import {
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { Link } from "react-router";

import type { PilotSnapshot } from "./controller";
import "./access.css";

type Destination = (path: string) => string;
type StateViewProps = {
  snapshot: PilotSnapshot;
  onRetryAllowance: () => void;
  destination: Destination;
};

const pilotContact = "mtnasim@illinois.edu";
const pilotMessage =
  "If you are part of pilot testing, please contact mtnasim@illinois.edu with any queries or feedback, or if you would like your pilot interview trial renewed.";

function Heading({ children }: { children: ReactNode }) {
  return (
    <h1 id="page-title" tabIndex={-1}>
      {children}
    </h1>
  );
}

function signInError(code: PilotSnapshot["error"]) {
  switch (code) {
    case "invalid_credentials":
      return "That email and code don't match an invited account.";
    case "rate_limited":
      return "Too many sign-in attempts. Please try again later.";
    case "unauthorized":
      return "Your session is no longer available. Please sign in again.";
    case "forbidden":
      return "This sign-in request could not be accepted. Please try again from this page.";
    case "invalid_request":
      return "Check your invited email and personal code, then try again.";
    case "unavailable":
      return "Pilot sign-in is temporarily unavailable. Please try again later.";
    case "invalid_response":
      return "We couldn’t verify the sign-in response. Please try again.";
    default:
      return "We couldn’t complete sign-in. Check your connection and try again.";
  }
}

export function LandingView({
  appName,
  personaName,
  destination,
}: {
  appName: string;
  personaName: string;
  destination: Destination;
}) {
  return (
    <section
      className="access-page access-landing"
      aria-labelledby="page-title"
    >
      <div className="access-landing-lead">
        <p className="access-eyebrow">Residency interview preparation</p>
        <Heading>
          Make room for <em>your own voice.</em>
        </Heading>
        <p className="access-intro">
          Practice speaking about your experience, thinking through a question,
          and finding the words that feel like you.
        </p>
        <p className="access-description">
          {appName} is a residency interview practice tool with {personaName},
          an AI interviewer. Choose a specialty and interview styles, practice a
          spoken conversation, then reflect with AI-generated feedback.
        </p>
        <div className="access-actions">
          <Link className="button access-primary" to={destination("/sign-in")}>
            Pilot sign-in <span aria-hidden="true">→</span>
          </Link>
          <Link className="access-text-link" to={destination("/setup")}>
            Explore setup preview <span aria-hidden="true">↗</span>
          </Link>
        </div>
        <p className="access-invitation-note">
          Pilot access is by invitation, using your invited email and personal
          code. The setup preview can be explored without an account.
        </p>
      </div>

      <aside className="access-folio" aria-labelledby="practice-format-title">
        <div className="access-folio-masthead">
          <span>The practice format</span>
          <span aria-hidden="true">01—03</span>
        </div>
        <h2 id="practice-format-title">
          A considered
          <br />
          <em>conversation.</em>
        </h2>
        <ol className="access-format-list">
          <li>
            <span aria-hidden="true">01</span>
            <div>
              <h3>Prepare with intention</h3>
              <p>
                Choose what you want to practice and a 15- or 30-minute format.
              </p>
            </div>
          </li>
          <li>
            <span aria-hidden="true">02</span>
            <div>
              <h3>Speak in your own words</h3>
              <p>
                Build familiarity with traditional, behavioral and situational
                questions.
              </p>
            </div>
          </li>
          <li>
            <span aria-hidden="true">03</span>
            <div>
              <h3>Take time to reflect</h3>
              <p>
                Use AI-generated observations as practice feedback, with your
                own judgment.
              </p>
            </div>
          </li>
        </ol>
        <p className="access-folio-footer">
          Practice, not a prediction of your residency match.
        </p>
      </aside>

      <div className="access-landing-footer">
        <p>
          <strong>Preparation with perspective.</strong> AI-generated feedback
          supports reflection and can be imperfect. It does not predict a
          residency match.
        </p>
        <div>
          <p className="access-eyebrow">Before the pilot opens</p>
          <p>
            The final privacy notice and acknowledgement process are awaiting
            approval. Interview access remains on hold.
          </p>
          <Link className="access-text-link" to={destination("/privacy")}>
            Read the pilot status <span aria-hidden="true">→</span>
          </Link>
        </div>
      </div>
    </section>
  );
}

export function SignInView({
  snapshot,
  onLogin,
  onRetry,
  destination,
}: {
  snapshot: PilotSnapshot;
  onLogin: (email: string, code: string) => Promise<void>;
  onRetry: () => void;
  destination: Destination;
}) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [showCode, setShowCode] = useState(false);
  const [fieldErrors, setFieldErrors] = useState<{
    email?: string;
    code?: string;
  }>({});
  const [unexpectedFailure, setUnexpectedFailure] = useState(false);
  const emailField = useRef<HTMLInputElement>(null);
  const codeField = useRef<HTMLInputElement>(null);
  const errorSummary = useRef<HTMLDivElement>(null);
  const mounted = useRef(true);
  const pending =
    snapshot.phase === "signing-in" ||
    snapshot.phase === "checking" ||
    snapshot.phase === "signing-out";
  const hasFieldErrors = Boolean(fieldErrors.email || fieldErrors.code);
  const failed = hasFieldErrors || Boolean(snapshot.error) || unexpectedFailure;

  useLayoutEffect(() => {
    if (failed) errorSummary.current?.focus();
  }, [failed, snapshot.error]);

  useEffect(() => {
    mounted.current = true;
    return () => {
      mounted.current = false;
    };
  }, []);

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (pending) return;
    const errors: typeof fieldErrors = {};
    if (!email.trim()) errors.email = "Enter your invited email.";
    else if (emailField.current?.validity.typeMismatch)
      errors.email = "Enter a valid email address.";
    if (!code.trim()) errors.code = "Enter your personal code.";
    setFieldErrors(errors);
    setUnexpectedFailure(false);
    if (errors.email || errors.code) {
      errorSummary.current?.focus();
      return;
    }
    // Clear the view before handing credentials to the existing request boundary.
    setEmail("");
    setCode("");
    setShowCode(false);
    try {
      void onLogin(email.trim(), code.trim()).catch(() => {
        if (mounted.current) setUnexpectedFailure(true);
      });
    } catch {
      setUnexpectedFailure(true);
    }
  }

  return (
    <section
      className="access-page access-sign-in"
      aria-labelledby="page-title"
    >
      <header className="access-copy">
        <p className="access-eyebrow">Invited pilot / Sign in</p>
        <Heading>
          A thoughtful <em>place to begin.</em>
        </Heading>
        <p className="access-intro">
          A little practice starts with a place to feel prepared.
        </p>
        <p className="access-description">
          Use the email address on your pilot invitation and the personal code
          provided by the pilot team.
        </p>
        <p className="access-pilot-support">
          Questions about access?
          <br />
          <a href={`mailto:${pilotContact}`}>{pilotContact}</a>
        </p>
      </header>

      <div className="access-sign-in-panel">
        {snapshot.notice === "expired" && (
          <p className="access-notice" role="status">
            Your session has expired or is no longer available. Please sign in
            again.
          </p>
        )}
        {snapshot.notice === "signed-out" && (
          <p className="access-notice" role="status">
            You’re signed out. Your in-memory practice view has been cleared.
          </p>
        )}
        {snapshot.notice === "logout-unconfirmed" && (
          <p className="access-error" role="alert">
            The practice view has been cleared, but server sign-out could not be
            confirmed. Retry sign-out before leaving a shared device.
          </p>
        )}

        {snapshot.session ? (
          <div className="access-signed-in" role="status">
            <h2>You’re signed in.</h2>
            <p>
              Your next step is the pilot privacy status. Interview access is
              still on hold.
            </p>
            <Link
              className="button access-primary"
              to={destination("/privacy")}
            >
              Review pilot status <span aria-hidden="true">→</span>
            </Link>
          </div>
        ) : snapshot.phase === "checking" ? (
          <div className="access-loading" role="status">
            <span className="access-loading-mark" aria-hidden="true" />
            <h2>Checking your session…</h2>
            <p>No credentials need to be entered yet.</p>
          </div>
        ) : snapshot.phase === "unavailable" ? (
          <div className="access-loading">
            <h2>Sign-in is temporarily unavailable.</h2>
            <p className="access-error" role="alert">
              We couldn’t check your session. Please try again.
            </p>
            <button className="button access-primary" onClick={onRetry}>
              Try again
            </button>
          </div>
        ) : (
          <form
            className="access-sign-in-form"
            onSubmit={submit}
            noValidate
            aria-busy={pending}
          >
            <div className="access-form-heading">
              <span aria-hidden="true">01</span>
              <h2>Your pilot invitation</h2>
            </div>
            {failed && (
              <div
                className="access-error"
                role="alert"
                tabIndex={-1}
                ref={errorSummary}
                aria-labelledby="sign-in-error-title"
              >
                <h3 id="sign-in-error-title">We couldn’t sign you in.</h3>
                {hasFieldErrors ? (
                  <ul>
                    {fieldErrors.email && (
                      <li>
                        <a
                          href="#pilot-email"
                          onClick={(event) => {
                            event.preventDefault();
                            emailField.current?.focus();
                          }}
                        >
                          {fieldErrors.email}
                        </a>
                      </li>
                    )}
                    {fieldErrors.code && (
                      <li>
                        <a
                          href="#pilot-code"
                          onClick={(event) => {
                            event.preventDefault();
                            codeField.current?.focus();
                          }}
                        >
                          {fieldErrors.code}
                        </a>
                      </li>
                    )}
                  </ul>
                ) : (
                  <p>{signInError(snapshot.error)}</p>
                )}
                {snapshot.error === "invalid_credentials" && (
                  <p>
                    For help with your invitation, contact{" "}
                    <a href={`mailto:${pilotContact}`}>{pilotContact}</a>.
                  </p>
                )}
              </div>
            )}
            <div className="access-field">
              <label htmlFor="pilot-email">Invited email</label>
              <input
                id="pilot-email"
                ref={emailField}
                type="email"
                name="email"
                autoComplete="username"
                inputMode="email"
                autoCapitalize="none"
                spellCheck={false}
                maxLength={512}
                value={email}
                disabled={pending}
                onChange={(event) => {
                  setEmail(event.target.value);
                  setFieldErrors((current) => ({
                    ...current,
                    email: undefined,
                  }));
                }}
                aria-invalid={Boolean(fieldErrors.email) || undefined}
                aria-describedby={
                  fieldErrors.email ? "email-help email-error" : "email-help"
                }
                required
              />
              <p id="email-help" className="access-field-help">
                The email address used for your invitation.
              </p>
              {fieldErrors.email && (
                <p id="email-error" className="access-field-error">
                  {fieldErrors.email}
                </p>
              )}
            </div>
            <div className="access-field">
              <label htmlFor="pilot-code">Personal code</label>
              <div className="access-code-input">
                <input
                  id="pilot-code"
                  ref={codeField}
                  type={showCode ? "text" : "password"}
                  name="code"
                  autoComplete="current-password"
                  autoCapitalize="none"
                  spellCheck={false}
                  maxLength={16}
                  value={code}
                  disabled={pending}
                  onChange={(event) => {
                    setCode(event.target.value);
                    setFieldErrors((current) => ({
                      ...current,
                      code: undefined,
                    }));
                  }}
                  aria-invalid={Boolean(fieldErrors.code) || undefined}
                  aria-describedby={
                    fieldErrors.code ? "code-help code-error" : "code-help"
                  }
                  required
                />
                <button
                  type="button"
                  aria-controls="pilot-code"
                  aria-pressed={showCode}
                  disabled={pending}
                  onClick={() => setShowCode((current) => !current)}
                >
                  {showCode ? "Hide code" : "Show code"}
                </button>
              </div>
              <p id="code-help" className="access-field-help">
                Paste your personal code, including its optional hyphen.
              </p>
              {fieldErrors.code && (
                <p id="code-error" className="access-field-error">
                  {fieldErrors.code}
                </p>
              )}
            </div>
            <button
              className="button access-primary access-sign-in-submit"
              type="submit"
              disabled={pending}
            >
              {snapshot.phase === "signing-in" ? "Signing in…" : "Sign in"}
              <span aria-hidden="true">→</span>
            </button>
            {snapshot.phase === "signing-in" && (
              <p className="access-feedback" role="status">
                Checking your invitation…
              </p>
            )}
            <p className="access-form-footnote">
              Your code is sent only to the sign-in service. This page does not
              save it in browser storage.
            </p>
          </form>
        )}
        <div className="access-form-boundary">
          <p>
            The final privacy notice is awaiting approval. Signing in does not
            start an interview.
          </p>
          <Link className="access-text-link" to={destination("/privacy")}>
            Read the pilot status <span aria-hidden="true">→</span>
          </Link>
        </div>
      </div>
    </section>
  );
}

function AllowancePanel({
  snapshot,
  onRetryAllowance,
}: Pick<StateViewProps, "snapshot" | "onRetryAllowance">) {
  if (!snapshot.session)
    return (
      <div className="access-allowance-state">
        <h2>Your practice allowance</h2>
        <p>Sign in with your invitation to check your account’s allowance.</p>
      </div>
    );
  if (snapshot.allowancePhase === "loading")
    return (
      <div className="access-allowance-state access-loading" role="status">
        <span className="access-loading-mark" aria-hidden="true" />
        <h2>Checking your allowance…</h2>
        <p>This check does not start an interview.</p>
      </div>
    );
  if (snapshot.allowancePhase === "error" || !snapshot.allowance)
    return (
      <div className="access-allowance-state">
        <h2>Allowance status unavailable</h2>
        <p className="access-error" role="alert">
          We couldn’t check your allowance. This does not mean an interview was
          used.
        </p>
        <button
          type="button"
          className="access-retry"
          onClick={onRetryAllowance}
        >
          Try allowance again <span aria-hidden="true">↻</span>
        </button>
      </div>
    );
  const allowance = snapshot.allowance;
  let title: string;
  let message: string;
  if (allowance.canStart) {
    title = "An interview is available on your account.";
    message =
      "Pilot setup remains on hold until the final privacy notice and acknowledgement process are approved.";
  } else if (allowance.reason === "capacity_unavailable") {
    title = "All interviewers are busy, please try again in a few minutes.";
    message =
      "This status check did not start an interview or use an allowance.";
  } else if (allowance.reason === "active_interview") {
    title = "An interview is already active or preparing.";
    message =
      "This page cannot start another interview. Refresh your status when the current session has finished.";
  } else {
    title = "Your account has no available interview right now.";
    message =
      "Your next availability comes from your account’s allowance status.";
  }
  return (
    <div className="access-allowance-state">
      <p className="access-eyebrow">Account status</p>
      <h2>{title}</h2>
      <p>{message}</p>
      {allowance.reason === "allowance_unavailable" && allowance.nextFreeAt && (
        <p className="access-next-date">
          Next free interview:{" "}
          <time dateTime={allowance.nextFreeAt}>
            {new Date(allowance.nextFreeAt).toLocaleString(undefined, {
              dateStyle: "long",
              timeStyle: "short",
            })}
          </time>
        </p>
      )}
      <button type="button" className="access-retry" onClick={onRetryAllowance}>
        Refresh allowance <span aria-hidden="true">↻</span>
      </button>
    </div>
  );
}

export function PrivacyHoldView({
  snapshot,
  onRetryAllowance,
  destination,
}: StateViewProps) {
  return (
    <section
      className="access-page access-privacy"
      aria-labelledby="page-title"
    >
      <header className="access-copy">
        <p className="access-eyebrow">Before practice / Pilot status</p>
        <Heading>
          Before practice, <em>a clear understanding.</em>
        </Heading>
        <p className="access-intro">
          Your preparation is personal. The pilot notice needs to be clear
          before you continue.
        </p>
        <Link className="access-text-link" to={destination("/")}>
          Return to the overview <span aria-hidden="true">↗</span>
        </Link>
      </header>
      <div className="access-privacy-content">
        <div className="access-hold">
          <p className="access-eyebrow">Awaiting approval</p>
          <h2>Privacy acknowledgement is not available yet.</h2>
          <p>
            The final pilot privacy notice and acknowledgement process are
            awaiting owner approval. Interview access remains on hold.
          </p>
          <p>
            This page does not ask you to accept a provisional notice. There is
            no acknowledgement to save or interview setup to continue into here.
          </p>
        </div>
        <AllowancePanel
          snapshot={snapshot}
          onRetryAllowance={onRetryAllowance}
        />
        <p className="access-private-footnote">
          For questions about pilot access, contact{" "}
          <a href={`mailto:${pilotContact}`}>{pilotContact}</a>.
        </p>
        {!snapshot.session && (
          <Link className="button access-primary" to={destination("/sign-in")}>
            Pilot sign-in <span aria-hidden="true">→</span>
          </Link>
        )}
      </div>
    </section>
  );
}

export function ComingSoonView({
  snapshot,
  onRetryAllowance,
  destination,
}: StateViewProps) {
  const exhausted =
    snapshot.allowancePhase === "ready" &&
    snapshot.allowance?.reason === "allowance_unavailable";
  return (
    <section
      className="access-page access-coming-soon"
      aria-labelledby="page-title"
    >
      <header className="access-copy">
        <p className="access-eyebrow">Pilot / Your next session</p>
        <Heading>
          {exhausted ? (
            <>
              Paid plans are <em>coming soon.</em>
            </>
          ) : (
            <>
              Your next <em>practice session.</em>
            </>
          )}
        </Heading>
        <p className="access-intro">
          A little preparation, whenever there’s room for the next conversation.
        </p>
        <Link className="access-text-link" to={destination("/privacy")}>
          Read the pilot status <span aria-hidden="true">→</span>
        </Link>
      </header>
      <div className="access-coming-soon-content">
        <AllowancePanel
          snapshot={snapshot}
          onRetryAllowance={onRetryAllowance}
        />
        <div className="access-pilot-message">
          <span className="access-rule" aria-hidden="true" />
          <p>{pilotMessage}</p>
          <a className="access-text-link" href={`mailto:${pilotContact}`}>
            Contact the pilot team <span aria-hidden="true">↗</span>
          </a>
        </div>
        <p className="access-private-footnote">
          The pilot privacy notice and acknowledgement process are still
          awaiting approval. No interview can be started from this page.
        </p>
        {!snapshot.session && (
          <Link className="button access-primary" to={destination("/sign-in")}>
            Pilot sign-in <span aria-hidden="true">→</span>
          </Link>
        )}
      </div>
    </section>
  );
}
