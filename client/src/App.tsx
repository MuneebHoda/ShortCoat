import { useEffect, useRef, useState, type ReactNode } from "react";
import {
  Link,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router";

import {
  createConfigClient,
  type ConfigClient,
  type PublicConfig,
} from "./config/client";
import {
  createInterviewController,
  type InterviewController,
} from "./interview/controller";
import { DeviceCheckView, InterviewView } from "./interview/views";

const pageTitles: Record<string, string> = {
  "/": "Residency interview practice",
  "/sign-in": "Sign in",
  "/privacy": "Your privacy",
  "/setup": "Practice setup",
  "/setup/cv-review": "CV review",
  "/setup/device-check": "Device check",
  "/interview": "Interview room",
  "/report": "Your report",
  "/coming-soon": "Coming soon",
  "/error": "Something went wrong",
  "/admin": "Staff area",
};

function PageFocus({ appName }: { appName: string }) {
  const { pathname } = useLocation();

  useEffect(() => {
    document.title = `${pageTitles[pathname] ?? "Page not found"} · ${appName}`;
    document.getElementById("page-title")?.focus();
  }, [appName, pathname]);

  return null;
}

function PageHeading({ children }: { children: ReactNode }) {
  return (
    <h1 id="page-title" tabIndex={-1}>
      {children}
    </h1>
  );
}

function PreviewPage({
  step,
  title,
  description,
  children,
}: {
  step: string;
  title: string;
  description: string;
  children?: ReactNode;
}) {
  return (
    <section className="content-page">
      <p className="eyebrow">{step}</p>
      <PageHeading>{title}</PageHeading>
      <p className="page-intro">{description}</p>
      <div className="notice">
        <span className="notice-mark" aria-hidden="true">
          i
        </span>
        <p>This is a preview. Interview practice is coming soon.</p>
      </div>
      {children}
    </section>
  );
}

function ApplicationShell({
  config,
  clientKind,
  interviewController,
}: {
  config: PublicConfig;
  clientKind: ConfigClient["kind"];
  interviewController?: InterviewController;
}) {
  const navigate = useNavigate();
  const [interview] = useState(
    () =>
      interviewController ?? createInterviewController({ startClient: null }),
  );
  const lifetime = useRef(0);
  useEffect(() => {
    const generation = ++lifetime.current;
    const finish = () => {
      if (lifetime.current === generation) void interview.dispose();
    };
    return () => queueMicrotask(finish);
  }, [interview]);
  const destination = (path: string) =>
    clientKind === "development-mock" ? `${path}?mock=1` : path;

  return (
    <>
      <PageFocus appName={config.appName} />
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      {(clientKind === "development-mock" || config.features.mockMode) && (
        <div className="development-banner" role="status">
          <strong>Development preview</strong>
          <span>
            {clientKind === "development-mock"
              ? "Synthetic configuration. No interview is started."
              : "Mock mode is on. No interview is started."}
          </span>
        </div>
      )}
      <header className="site-header">
        <Link
          className="brand"
          to={destination("/")}
          aria-label={`${config.appName} home`}
        >
          <span className="brand-symbol" aria-hidden="true">
            m
          </span>
          <span className="brand-name">{config.appName}</span>
        </Link>
        <nav className="primary-nav" aria-label="Main navigation">
          <NavLink to={destination("/")} end>
            Overview
          </NavLink>
          <NavLink to={destination("/setup")}>Practice setup</NavLink>
          <NavLink to={destination("/privacy")}>Privacy</NavLink>
        </nav>
        <Link
          className="button button-small button-outline"
          to={destination("/sign-in")}
        >
          Sign in <span aria-hidden="true">↗</span>
        </Link>
      </header>
      <main id="main-content" className="main-content" tabIndex={-1}>
        <Routes>
          <Route
            path="/"
            element={
              <section className="landing">
                <div className="hero-copy">
                  <p className="eyebrow">Residency interview practice</p>
                  <PageHeading>
                    Your next interview starts with <em>practice.</em>
                  </PageHeading>
                  <p className="hero-description">
                    Make space to find your voice, reflect on your experience,
                    and approach interview day with a little more confidence.
                  </p>
                  <div className="hero-actions">
                    <Link className="button" to={destination("/setup")}>
                      Explore the practice journey{" "}
                      <span aria-hidden="true">→</span>
                    </Link>
                    <Link className="text-link" to={destination("/privacy")}>
                      Read about privacy
                    </Link>
                  </div>
                  <p className="preview-note">
                    <span className="status-dot" aria-hidden="true" />
                    Early preview · Interview practice is coming soon.
                  </p>
                </div>
                <aside
                  className="journey-preview"
                  aria-labelledby="journey-heading"
                >
                  <p className="eyebrow">A moment to prepare</p>
                  <h2 id="journey-heading">A thoughtful practice journey.</h2>
                  <ol className="journey-list">
                    <li>
                      <span>01</span>
                      <div>
                        <h3>Make it your own</h3>
                        <p>
                          Explore a specialty, interview style, and practice
                          length.
                        </p>
                      </div>
                    </li>
                    <li>
                      <span>02</span>
                      <div>
                        <h3>Find your rhythm</h3>
                        <p>
                          Practice speaking with {config.personaName}, an AI
                          interviewer.
                        </p>
                      </div>
                    </li>
                    <li>
                      <span>03</span>
                      <div>
                        <h3>Reflect and grow</h3>
                        <p>Return to your experience with useful coaching.</p>
                      </div>
                    </li>
                  </ol>
                  <div className="preview-card-footer">
                    Journey preview <span>Built around your preparation</span>
                  </div>
                </aside>
                <div className="landing-note">
                  <span aria-hidden="true">✦</span>
                  <p>
                    A place to practice being yourself.
                    <br />
                    <strong>One conversation at a time.</strong>
                  </p>
                </div>
              </section>
            }
          />
          <Route
            path="/sign-in"
            element={
              <PreviewPage
                step="Your practice journey"
                title="A place to begin."
                description="Pilot sign-in is being prepared. You cannot sign in or enter account details in this preview."
              >
                <Link className="button" to={destination("/privacy")}>
                  Preview the next step <span aria-hidden="true">→</span>
                </Link>
              </PreviewPage>
            }
          />
          <Route
            path="/privacy"
            element={
              <section className="content-page">
                <p className="eyebrow">Before you begin</p>
                <PageHeading>Your preparation is personal.</PageHeading>
                <p className="page-intro">
                  Understand the experience before sharing anything.
                </p>
                <div className="plain-card">
                  <h2>In this preview</h2>
                  <p>
                    You can explore the pages. There are no document uploads,
                    recordings, interviews, or reports to submit here.
                  </p>
                  <h2>When practice becomes available</h2>
                  <p>
                    You will receive a privacy notice before using the interview
                    features. It will explain what information is used and how
                    the services involved handle it.
                  </p>
                  <p>
                    {config.personaName} is an AI interviewer. {config.appName}{" "}
                    is for practice and does not predict a residency match.
                  </p>
                </div>
                <Link className="button" to={destination("/setup")}>
                  Explore practice setup <span aria-hidden="true">→</span>
                </Link>
              </section>
            }
          />
          <Route
            path="/setup"
            element={
              <section className="content-page setup-page">
                <p className="eyebrow">Make it your own</p>
                <PageHeading>A little space to prepare.</PageHeading>
                <p className="page-intro">
                  Explore the planned practice options. This preview does not
                  save selections or start an interview.
                </p>
                <section
                  className="setup-section"
                  aria-labelledby="specialties-heading"
                >
                  <div className="section-heading">
                    <span>01</span>
                    <div>
                      <h2 id="specialties-heading">Your specialty</h2>
                      <p>
                        Internal Medicine is the first specialty in this
                        preview.
                      </p>
                    </div>
                  </div>
                  <ul className="specialty-list">
                    {config.specialties.map((specialty) => (
                      <li
                        key={specialty.id}
                        className={
                          specialty.status === "active"
                            ? "specialty specialty-active"
                            : "specialty"
                        }
                      >
                        <span>{specialty.name}</span>
                        <span
                          className={
                            specialty.status === "active"
                              ? "availability available"
                              : "availability"
                          }
                        >
                          {specialty.status === "active"
                            ? "Available"
                            : "Coming soon"}
                        </span>
                      </li>
                    ))}
                  </ul>
                </section>
                <div className="setup-details">
                  <section
                    className="setup-section"
                    aria-labelledby="styles-heading"
                  >
                    <div className="section-heading">
                      <span>02</span>
                      <div>
                        <h2 id="styles-heading">Interview style</h2>
                        <p>A different way to find your footing.</p>
                      </div>
                    </div>
                    <ul className="option-list">
                      {config.styles.map((style) => (
                        <li key={style.id}>{style.name}</li>
                      ))}
                    </ul>
                  </section>
                  <section
                    className="setup-section"
                    aria-labelledby="length-heading"
                  >
                    <div className="section-heading">
                      <span>03</span>
                      <div>
                        <h2 id="length-heading">Time to practice</h2>
                        <p>A moment that fits your day.</p>
                      </div>
                    </div>
                    <ul className="option-list">
                      {config.targetMinutesOptions.map((minutes) => (
                        <li key={minutes}>{minutes} minutes</li>
                      ))}
                    </ul>
                  </section>
                </div>
                <div className="notice">
                  <span className="notice-mark" aria-hidden="true">
                    i
                  </span>
                  <p>
                    Preview only. Setup and interview controls are being
                    prepared.
                  </p>
                </div>
                <Link className="button" to={destination("/setup/cv-review")}>
                  Preview CV review <span aria-hidden="true">→</span>
                </Link>
              </section>
            }
          />
          <Route
            path="/setup/cv-review"
            element={
              <PreviewPage
                step="Your practice journey · CV review"
                title="Your experience, in your words."
                description="CV upload and profile review are being prepared. No documents or personal information can be submitted in this preview."
              >
                <Link
                  className="button"
                  to={destination("/setup/device-check")}
                >
                  Preview device check <span aria-hidden="true">→</span>
                </Link>
              </PreviewPage>
            }
          />
          <Route
            path="/setup/device-check"
            element={
              <DeviceCheckView
                controller={interview}
                onStarted={() => navigate(destination("/interview"))}
                onPreview={() => navigate(destination("/interview"))}
              />
            }
          />
          <Route
            path="/interview"
            element={
              <InterviewView
                controller={interview}
                onBack={() => navigate(destination("/setup/device-check"))}
              />
            }
          />
          <Route
            path="/report"
            element={
              <PreviewPage
                step="Your practice journey · Reflection"
                title="Room to reflect and grow."
                description="Your practice feedback will appear here when reporting is available. There is no report or score to view or download in this preview."
              >
                <Link className="text-link" to={destination("/setup")}>
                  Back to practice setup <span aria-hidden="true">→</span>
                </Link>
              </PreviewPage>
            }
          />
          <Route
            path="/coming-soon"
            element={
              <PreviewPage
                step="Looking ahead"
                title="More room to practice."
                description="Additional specialties and paid plans are coming soon. Internal Medicine is the first specialty in this preview."
              >
                <Link className="button" to={destination("/setup")}>
                  Explore the practice options <span aria-hidden="true">→</span>
                </Link>
              </PreviewPage>
            }
          />
          <Route
            path="/error"
            element={
              <section className="content-page">
                <p className="eyebrow">Let’s try again</p>
                <PageHeading>Something went wrong.</PageHeading>
                <p className="page-intro">
                  You can return to the overview and explore the preview again.
                </p>
                <Link className="button" to={destination("/")}>
                  Return to the overview <span aria-hidden="true">→</span>
                </Link>
              </section>
            }
          />
          <Route
            path="/admin"
            element={
              <PreviewPage
                step="Staff area"
                title="A place for the pilot team."
                description="Administrative tools are being prepared. No account information, usage data, or administrative actions are available on this page."
              />
            }
          />
          <Route
            path="*"
            element={
              <section className="content-page">
                <p className="eyebrow">A small detour</p>
                <PageHeading>Page not found.</PageHeading>
                <p className="page-intro">
                  This page is not part of the practice preview.
                </p>
                <Link className="button" to={destination("/")}>
                  Return to the overview <span aria-hidden="true">→</span>
                </Link>
              </section>
            }
          />
        </Routes>
      </main>
      <footer className="site-footer">
        <div>
          <Link className="footer-brand" to={destination("/")}>
            {config.appName}
          </Link>
          <p>A little practice. A clearer next step.</p>
        </div>
        <nav aria-label="More information">
          <Link to={destination("/privacy")}>Privacy</Link>
          <Link to={destination("/coming-soon")}>Coming soon</Link>
          <Link to={destination("/admin")}>Staff area</Link>
        </nav>
        <p className="footer-note">For practice. For your next chapter.</p>
      </footer>
    </>
  );
}

export default function App({
  configClient,
  interviewController,
}: {
  configClient?: ConfigClient;
  interviewController?: InterviewController;
}) {
  const [client] = useState(() => configClient ?? createConfigClient());
  const [config, setConfig] = useState<PublicConfig | null>(null);
  const [failed, setFailed] = useState(false);
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    const controller = new AbortController();
    client.load(controller.signal).then(
      (loadedConfig) => {
        if (!controller.signal.aborted) setConfig(loadedConfig);
      },
      () => {
        if (!controller.signal.aborted) setFailed(true);
      },
    );
    return () => controller.abort();
  }, [attempt, client]);

  if (!config) {
    return (
      <main className="loading-page" id="main-content">
        <p className="eyebrow">Matchwise</p>
        <PageHeading>
          {failed ? "We couldn’t load the preview." : "A moment to prepare."}
        </PageHeading>
        <p role={failed ? "alert" : "status"}>
          {failed
            ? "Please try again. No interview has been started."
            : "Loading practice options…"}
        </p>
        {failed && (
          <button
            className="button"
            type="button"
            onClick={() => {
              setFailed(false);
              setAttempt((value) => value + 1);
            }}
          >
            Try again
          </button>
        )}
      </main>
    );
  }

  return (
    <ApplicationShell
      config={config}
      clientKind={client.kind}
      interviewController={interviewController}
    />
  );
}
