import {
  useCallback,
  useEffect,
  useRef,
  useState,
  useSyncExternalStore,
  type ReactNode,
} from "react";
import {
  Link,
  Navigate,
  NavLink,
  Route,
  Routes,
  useLocation,
  useNavigate,
} from "react-router";

import {
  createConfigClient,
  type ConfigClient,
  type LoadedConfig,
  type PublicConfig,
} from "./config/client";
import {
  createInterviewController,
  type InterviewController,
} from "./interview/controller";
import { DeviceCheckView, InterviewView } from "./interview/views";
import { SetupForm } from "./setup/SetupForm";
import { SetupJourney, type InterviewFactory } from "./setup/SetupJourney";
import { SetupProgress } from "./setup/PreferenceFlow";
import { MotionProvider, MotionToggle } from "./ui/Motion";
import { useMotion } from "./ui/useMotion";
import { createSetupClient, type SetupClient } from "./setup/api";
import { createPrivacyClient, type PrivacyClient } from "./access/privacy";
import { PrivacyNoticeView } from "./access/PrivacyNotice";
import type { ComingSoonSpecialty } from "./setup/options";
import { createPilotClient, type PilotClient } from "./access/api";
import {
  createPilotController,
  nextPilotPath,
  type PilotController,
  type PilotSnapshot,
} from "./access/controller";
import {
  AllowancePanel,
  InterviewsPaused,
  LandingView,
  SignInView,
  ComingSoonView,
} from "./access/views";
import {
  createAnalyticsClient,
  type AnalyticsClient,
} from "./analytics/client";
import { NavigationAnalytics } from "./analytics/NavigationAnalytics";
import { AdminDashboard } from "./admin/AdminDashboard";
import { ReportView } from "./report/ReportView";

const pageTitles: Record<string, string> = {
  "/": "Residency interview practice",
  "/sign-in": "Sign in",
  "/privacy": "Your privacy",
  "/setup": "Practice setup",
  "/setup/documents": "Optional documents",
  "/setup/cv-review": "CV review",
  "/setup/device-check": "Device check",
  "/interview": "Interview room",
  "/report": "Your report",
  "/coming-soon": "Coming soon",
  "/error": "Something went wrong",
  "/admin": "Staff area",
};

function PageFocus({ appName, title }: { appName: string; title?: string }) {
  const { pathname } = useLocation();

  useEffect(() => {
    document.title = `${title ?? pageTitles[pathname] ?? "Page not found"} · ${appName}`;
    document.getElementById("page-title")?.focus();
  }, [appName, pathname, title]);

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

type PrivacyState =
  "signed-out" | "loading" | "error" | "required" | "acknowledged";

function SessionAction({
  snapshot,
  pilot,
  signInPath,
}: {
  snapshot: PilotSnapshot;
  pilot: PilotController;
  signInPath?: string;
}) {
  const { phase, notice, session } = snapshot;
  if (
    session ||
    phase === "signing-in" ||
    phase === "signing-out" ||
    notice === "logout-unconfirmed"
  ) {
    return (
      <button
        className="button button-small button-outline"
        type="button"
        disabled={phase === "signing-out"}
        onClick={() => void pilot.logout()}
      >
        {phase === "signing-out"
          ? "Signing out…"
          : phase === "signing-in"
            ? "Cancel sign-in"
            : notice === "logout-unconfirmed"
              ? "Retry sign-out"
              : "Sign out"}
      </button>
    );
  }
  return signInPath ? (
    <Link className="button button-small button-outline" to={signInPath}>
      Sign in <span aria-hidden="true">↗</span>
    </Link>
  ) : null;
}

// Staff and paused students only need account access. Neither mounts the
// interview journey, analytics, privacy acknowledgement or allowance requests.
function AccessWorkspace({
  config,
  staff,
  preview,
  pilot,
  snapshot,
}: {
  config: LoadedConfig;
  staff: boolean;
  preview: boolean;
  pilot: PilotController;
  snapshot: PilotSnapshot;
}) {
  const destination = (path: string) => (preview ? `${path}?mock=1` : path);
  const recheckAccess = useCallback(() => void pilot.restore(false), [pilot]);
  const paused = config.interviewsPaused === true;
  return (
    <div className="app-shell staff-shell">
      <PageFocus
        appName={config.appName}
        title={
          paused && !staff && snapshot.session
            ? "Interviews are paused"
            : undefined
        }
      />
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      <header className="site-header">
        <Link
          className="brand"
          to={staff ? destination("/admin") : "/"}
          reloadDocument={!staff}
          aria-label={
            staff ? `${config.appName} staff area` : `${config.appName} home`
          }
        >
          <span className="brand-symbol" aria-hidden="true">
            S
          </span>
          <span className="brand-name">{config.appName}</span>
        </Link>
        <SessionAction pilot={pilot} snapshot={snapshot} />
      </header>
      <main id="main-content" className="main-content" tabIndex={-1}>
        {preview || snapshot.session?.isAdmin ? (
          <AdminDashboard
            preview={preview}
            paused={paused}
            onAccessDenied={recheckAccess}
          />
        ) : snapshot.session && paused ? (
          <InterviewsPaused />
        ) : snapshot.session ? (
          <section className="content-page">
            <PageHeading>Administration</PageHeading>
            <p role="alert">Administrator access is required.</p>
            <Link className="button button-outline" to="/">
              Return to overview
            </Link>
          </section>
        ) : (
          <SignInView
            staff={staff}
            paused={paused}
            snapshot={snapshot}
            onLogin={(email, code) => pilot.login(email, code, false)}
            onRetry={recheckAccess}
            destination={destination}
          />
        )}
      </main>
    </div>
  );
}

function ApplicationShell({
  config,
  clientKind,
  interviewController,
  pilot,
  snapshot,
  developmentJourney,
  privacyClient,
  analytics,
}: {
  config: PublicConfig;
  clientKind: ConfigClient["kind"];
  interviewController?: InterviewController;
  pilot: PilotController;
  snapshot: PilotSnapshot;
  developmentJourney?: DevelopmentJourney;
  privacyClient: PrivacyClient;
  analytics: AnalyticsClient;
}) {
  const { enabled: motionEnabled } = useMotion();
  const navigate = useNavigate();
  const { pathname } = useLocation();
  const handledNotice = useRef(false);
  const exitDialog = useRef<HTMLDialogElement>(null);
  const exitTrigger = useRef<HTMLAnchorElement | HTMLButtonElement | null>(
    null,
  );
  const practicing = pathname.startsWith("/setup") || pathname === "/interview";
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
  const destination = useCallback(
    (path: string) =>
      clientKind === "development-mock"
        ? `${path}?mock=1${developmentJourney ? "&demo=1" : ""}`
        : path,
    [clientKind, developmentJourney],
  );
  const integrated =
    import.meta.env.DEV &&
    clientKind === "development-mock" &&
    developmentJourney;
  // The production composition (#114): real HTTP clients and start client,
  // reached only after sign-in, an available allowance and the current notice.
  const production = clientKind === "http" && !config.features.mockMode;
  const [productionSetup] = useState(() =>
    production ? createSetupClient() : null,
  );
  const signedIn = snapshot.session !== null;
  // A student who first visited the staff URL has no allowance loaded yet.
  useEffect(() => {
    if (
      signedIn &&
      snapshot.phase === "signed-in" &&
      snapshot.allowancePhase === "idle"
    )
      void pilot.refreshAllowance();
  }, [pilot, signedIn, snapshot.phase, snapshot.allowancePhase]);
  // Server answers are kept per sign-in lifecycle; anything older reads as loading.
  const session = `${snapshot.lifecycle}:${signedIn}`;
  const [server, setServer] = useState<{
    session: string;
    state: PrivacyState;
  } | null>(null);
  const [localAcknowledged, setLocalAcknowledged] = useState(false);
  const privacySession = useRef<AbortController | null>(null);
  useEffect(() => {
    if (!signedIn || !production) return;
    const abort = new AbortController();
    privacySession.current = abort;
    privacyClient.status(abort.signal).then(
      (status) => {
        if (!abort.signal.aborted)
          setServer({
            session,
            state: status.acknowledged ? "acknowledged" : "required",
          });
      },
      () => {
        if (!abort.signal.aborted) setServer({ session, state: "error" });
      },
    );
    return () => {
      abort.abort();
      privacySession.current = null;
    };
  }, [privacyClient, production, signedIn, session]);
  const privacy: PrivacyState = !signedIn
    ? "signed-out"
    : !production
      ? localAcknowledged
        ? "acknowledged"
        : "required"
      : server?.session === session
        ? server.state
        : "loading";
  const acknowledge = useCallback(async () => {
    if (!production) {
      setLocalAcknowledged(true);
      return true;
    }
    const signal = privacySession.current?.signal;
    if (!signal || signal.aborted) return false;
    try {
      const status = await privacyClient.acknowledge(signal);
      if (signal.aborted) return false;
      setServer({
        session,
        state: status.acknowledged ? "acknowledged" : "required",
      });
      return status.acknowledged;
    } catch {
      return false;
    }
  }, [privacyClient, production, session]);
  const allowanceUsed = snapshot.allowance?.reason === "allowance_unavailable";
  const journey = integrated
    ? integrated
    : production && productionSetup && signedIn && !allowanceUsed
      ? privacy === "acknowledged"
        ? { client: productionSetup }
        : null
      : null;
  // A stored session is restored before any redirect, so a reload stays put.
  const guard = (): ReactNode =>
    snapshot.phase === "checking" ? (
      <section className="content-page">
        <PageHeading>A moment to prepare.</PageHeading>
        <p role="status">Checking your sign-in…</p>
      </section>
    ) : !signedIn ? (
      <Navigate to={destination("/sign-in")} replace />
    ) : allowanceUsed ? (
      <Navigate to={destination("/coming-soon")} replace />
    ) : privacy === "loading" ? (
      <section className="content-page">
        <PageHeading>A moment to prepare.</PageHeading>
        <p role="status">Checking your privacy acknowledgement…</p>
      </section>
    ) : (
      <Navigate to={destination("/privacy")} replace />
    );
  // The funnel's setup step: once per sign-in, when the real setup opens.
  const setupCounted = useRef<string | null>(null);
  const settingUp = production && journey !== null && pathname === "/setup";
  useEffect(() => {
    if (!settingUp || setupCounted.current === session) return;
    setupCounted.current = session;
    void analytics.emit("setup_started");
  }, [analytics, session, settingUp]);
  const comingSoon = useCallback(
    (specialty: ComingSoonSpecialty) =>
      void analytics.emit("coming_soon_specialty_tapped", { specialty }),
    [analytics],
  );
  const reauthenticate = useCallback(() => {
    void pilot.restore();
  }, [pilot]);

  useEffect(() => {
    if (
      pathname === "/sign-in" &&
      snapshot.session &&
      (snapshot.allowancePhase === "ready" ||
        snapshot.allowancePhase === "error")
    ) {
      navigate(
        destination(
          snapshot.allowance ? nextPilotPath(snapshot.allowance) : "/privacy",
        ),
        { replace: true },
      );
    }
    if (snapshot.notice && !handledNotice.current) {
      handledNotice.current = true;
      if (pathname !== "/sign-in") {
        navigate(destination("/sign-in"), { replace: true });
      }
    }
  }, [navigate, pathname, snapshot, destination]);

  return (
    <div
      className={`app-shell${practicing ? " practice-shell" : ""}${pathname === "/setup" ? " in-preferences" : ""}${pathname === "/" ? " landing-shell" : ""}${pathname === "/interview" ? " in-interview" : ""}`}
      data-motion={motionEnabled ? "on" : "off"}
    >
      <PageFocus appName={config.appName} />
      <a className="skip-link" href="#main-content">
        Skip to content
      </a>
      {(clientKind === "development-mock" || config.features.mockMode) && (
        <div className="development-banner" role="status">
          <strong>
            {integrated ? "Synthetic interview demo" : "Development preview"}
          </strong>
          <span>
            {integrated
              ? "Fictional data and simulated interview events. No speech is recorded and no live services are called."
              : clientKind === "development-mock"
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
          onClick={(event) => {
            if (practicing) {
              event.preventDefault();
              exitTrigger.current = event.currentTarget;
              exitDialog.current?.showModal();
            }
          }}
        >
          <span className="brand-symbol" aria-hidden="true">
            S
          </span>
          <span className="brand-name">{config.appName}</span>
        </Link>
        <nav className="primary-nav" aria-label="Main navigation">
          {practicing ? (
            <span className="practice-shell-label">Your practice studio</span>
          ) : (
            <>
              <NavLink to={destination("/")} end>
                Overview
              </NavLink>
              <NavLink to={destination("/setup")}>Practice setup</NavLink>
            </>
          )}
          <NavLink to={destination("/privacy")}>Privacy</NavLink>
          <MotionToggle />
          {practicing && (
            <button
              className="practice-exit"
              onClick={(event) => {
                exitTrigger.current = event.currentTarget;
                exitDialog.current?.showModal();
              }}
            >
              Exit practice <span aria-hidden="true">↗</span>
            </button>
          )}
        </nav>
        <SessionAction
          pilot={pilot}
          snapshot={snapshot}
          signInPath={destination("/sign-in")}
        />
      </header>
      {practicing && (
        <dialog
          ref={exitDialog}
          className="practice-exit-dialog"
          aria-labelledby="exit-practice-title"
          aria-describedby="exit-practice-description"
          onClose={() => exitTrigger.current?.focus()}
        >
          <h2 id="exit-practice-title">Leave practice?</h2>
          <p id="exit-practice-description">
            Leaving clears this setup and closes any interview connection. You
            cannot resume this session after leaving.
          </p>
          <div className="practice-exit-actions">
            <button
              className="button"
              autoFocus
              onClick={() => exitDialog.current?.close()}
            >
              Stay in practice
            </button>
            <button
              className="button button-outline"
              onClick={() => {
                exitDialog.current?.close();
                navigate(destination("/"));
              }}
            >
              Leave practice
            </button>
          </div>
        </dialog>
      )}
      <main id="main-content" className="main-content" tabIndex={-1}>
        {!journey && practicing && pathname !== "/setup/documents" && (
          <SetupProgress
            step={
              pathname === "/interview"
                ? 5
                : pathname.endsWith("device-check")
                  ? 4
                  : pathname.endsWith("cv-review")
                    ? 3
                    : 1
            }
          />
        )}
        {journey &&
        (pathname.startsWith("/setup") || pathname === "/interview") ? (
          <SetupJourney
            config={config}
            client={journey.client}
            interviewFactory={
              integrated ? integrated.interviewFactory : undefined
            }
            sampleStatement={
              integrated ? integrated.sampleStatement : undefined
            }
            onUnauthorized={reauthenticate}
            onComingSoon={comingSoon}
            showSurvey={production}
          />
        ) : production &&
          (pathname.startsWith("/setup") || pathname === "/interview") ? (
          guard()
        ) : (
          <Routes>
            <Route
              path="/"
              element={
                <LandingView
                  appName={config.appName}
                  personaName={config.personaName}
                  demo={!!integrated}
                  studentHome={signedIn && !integrated}
                  destination={destination}
                />
              }
            />
            <Route
              path="/sign-in"
              element={
                <SignInView
                  snapshot={snapshot}
                  onLogin={pilot.login}
                  onRetry={() => void pilot.restore()}
                  destination={destination}
                />
              }
            />
            <Route
              path="/privacy"
              element={
                <PrivacyNoticeView
                  state={privacy}
                  onAcknowledge={acknowledge}
                  onContinue={() => navigate(destination("/setup"))}
                  signIn={
                    <Link className="button" to={destination("/sign-in")}>
                      Sign in to continue <span aria-hidden="true">→</span>
                    </Link>
                  }
                  account={
                    snapshot.session && (
                      <AllowancePanel
                        snapshot={snapshot}
                        onRetryAllowance={() => void pilot.refreshAllowance()}
                      />
                    )
                  }
                />
              }
            />
            <Route
              path="/setup"
              element={
                <SetupForm previewHref={destination("/setup/cv-review")} />
              }
            />
            <Route
              path="/setup/documents"
              element={<Navigate to={destination("/privacy")} replace />}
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
                  reportOptions={{
                    specialty: "Internal Medicine",
                    features: config.features,
                  }}
                  onBack={() => navigate(destination("/setup/device-check"))}
                />
              }
            />
            <Route
              path="/report"
              element={
                interview.reports ? (
                  <ReportView
                    controller={interview.reports}
                    options={{
                      specialty: "Internal Medicine",
                      features: config.features,
                    }}
                  />
                ) : (
                  <section className="content-page">
                    <PageHeading>No report available</PageHeading>
                    <p>A closed report cannot be recovered.</p>
                  </section>
                )
              }
            />
            <Route
              path="/coming-soon"
              element={
                <ComingSoonView
                  snapshot={snapshot}
                  onRetryAllowance={() => void pilot.refreshAllowance()}
                  destination={destination}
                />
              }
            />
            <Route
              path="/error"
              element={
                <section className="content-page">
                  <p className="eyebrow">Let’s try again</p>
                  <PageHeading>Something went wrong.</PageHeading>
                  <p className="page-intro">
                    You can return to the overview and explore the preview
                    again.
                  </p>
                  <Link className="button" to={destination("/")}>
                    Return to the overview <span aria-hidden="true">→</span>
                  </Link>
                </section>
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
        )}
      </main>
      {!practicing && (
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
            {!signedIn && <Link to={destination("/admin")}>Staff area</Link>}
          </nav>
          <p className="footer-note">For practice. For your next chapter.</p>
        </footer>
      )}
    </div>
  );
}

function Application({
  configClient,
  interviewController,
  pilotClient,
  developmentJourney,
  analyticsClient,
  privacyClient,
}: {
  configClient?: ConfigClient;
  interviewController?: InterviewController;
  pilotClient?: PilotClient;
  developmentJourney?: DevelopmentJourney;
  analyticsClient?: AnalyticsClient;
  privacyClient?: PrivacyClient;
}) {
  const [client] = useState(() => configClient ?? createConfigClient());
  const { pathname } = useLocation();
  const staffRoute = /^\/admin\/*$/i.test(pathname);
  const [initialStaffRoute] = useState(staffRoute);
  const [pilot] = useState(() =>
    createPilotController(pilotClient ?? createPilotClient()),
  );
  const snapshot = useSyncExternalStore(pilot.subscribe, pilot.snapshot);
  const pilotLifetime = useRef(0);
  const [config, setConfig] = useState<LoadedConfig | null>(null);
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

  useEffect(() => {
    if (!config) return;
    const generation = ++pilotLifetime.current;
    void pilot.restore(!initialStaffRoute && !config.interviewsPaused);
    const finish = () => {
      if (pilotLifetime.current === generation) pilot.dispose();
    };
    return () => queueMicrotask(finish);
  }, [config, initialStaffRoute, pilot]);

  useEffect(() => {
    if (!config) return;
    const revalidate = () => {
      if (document.visibilityState === "visible" && pilot.snapshot().session)
        void pilot.restore(!staffRoute && !config.interviewsPaused);
    };
    window.addEventListener("focus", revalidate);
    document.addEventListener("visibilitychange", revalidate);
    return () => {
      window.removeEventListener("focus", revalidate);
      document.removeEventListener("visibilitychange", revalidate);
    };
  }, [config, staffRoute, pilot]);

  if (!config) {
    return (
      <main className="loading-page" id="main-content">
        <p className="eyebrow">ShortCoat</p>
        <PageHeading>
          {failed
            ? "We couldn’t load the application."
            : "Opening your workspace"}
        </PageHeading>
        <p role={failed ? "alert" : "status"}>
          {failed ? "Please try again." : "Loading configuration…"}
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

  if (snapshot.phase === "checking" && !snapshot.session) {
    return (
      <main className="loading-page" id="main-content">
        <p role="status">Checking your sign-in…</p>
      </main>
    );
  }
  const preview = client.kind === "development-mock";
  if (snapshot.session?.isAdmin && pathname !== "/admin") {
    return <Navigate to={preview ? "/admin?mock=1" : "/admin"} replace />;
  }
  if (config.interviewsPaused && !snapshot.session?.isAdmin) {
    if (snapshot.session && pathname !== "/setup")
      return <Navigate to="/setup" replace />;
    if (!snapshot.session && !staffRoute && pathname !== "/sign-in")
      return <Navigate to="/sign-in" replace />;
  }
  if (staffRoute || config.interviewsPaused) {
    return (
      <AccessWorkspace
        key={snapshot.lifecycle}
        staff={staffRoute}
        config={config}
        preview={preview}
        pilot={pilot}
        snapshot={snapshot}
      />
    );
  }
  return (
    <StudentWorkspace
      config={config}
      clientKind={client.kind}
      pilot={pilot}
      snapshot={snapshot}
      developmentJourney={developmentJourney}
      privacyClient={privacyClient}
      analyticsClient={analyticsClient}
      interviewController={interviewController}
    />
  );
}

function StudentWorkspace({
  privacyClient,
  analyticsClient,
  ...props
}: Omit<
  Parameters<typeof ApplicationShell>[0],
  "privacyClient" | "analytics"
> & {
  privacyClient?: PrivacyClient;
  analyticsClient?: AnalyticsClient;
}) {
  const [privacy] = useState(() => privacyClient ?? createPrivacyClient());
  const [analytics] = useState(
    () => analyticsClient ?? createAnalyticsClient(),
  );
  const { config, clientKind, snapshot, interviewController } = props;
  return (
    <>
      <NavigationAnalytics
        client={analytics}
        enabled={clientKind === "http" && !config.features.mockMode}
        signedIn={snapshot.session !== null}
      />
      <ApplicationShell
        key={snapshot.lifecycle}
        {...props}
        interviewController={
          snapshot.lifecycle === 0 ? interviewController : undefined
        }
        privacyClient={privacy}
        analytics={analytics}
      />
    </>
  );
}

export default function App(props: Parameters<typeof Application>[0]) {
  return (
    <MotionProvider>
      <Application {...props} />
    </MotionProvider>
  );
}

// Supplied only by the isolated development entry; production has no readiness override.
export type DevelopmentJourney = Readonly<{
  client: SetupClient;
  interviewFactory?: InterviewFactory;
  sampleStatement?: string;
}>;
