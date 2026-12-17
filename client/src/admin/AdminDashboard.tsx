import { useEffect, useRef, useState, type FormEvent } from "react";
import {
  AdminError,
  createAdminClient,
  parseDashboard,
  type AdminClient,
  type Admission,
  type Dashboard,
  type Filters,
} from "./api";
import { Insights } from "./Insights";
import "./admin.css";

// Release admission (#109, decision D3): pause new starts, watch the drain, reopen.
function AdmissionPanel({
  client,
  failure,
}: {
  client: AdminClient;
  failure: (error: unknown) => void;
}) {
  const [status, setStatus] = useState<Admission | null>(null);
  const [confirming, setConfirming] = useState(false);
  const [pending, setPending] = useState(false);
  const [refresh, setRefresh] = useState(0);
  // The parent's handler changes identity each render; read the latest via a ref.
  const report = useRef(failure);
  useEffect(() => {
    report.current = failure;
  });

  useEffect(() => {
    const abort = new AbortController();
    client
      .admission(abort.signal)
      .then(setStatus)
      .catch((cause: unknown) => {
        if (!abort.signal.aborted) report.current(cause);
      });
    return () => abort.abort();
  }, [client, refresh]);

  async function change() {
    if (!status || pending) return;
    setPending(true);
    try {
      setStatus(await client.setAdmission(!status.paused));
    } catch (cause) {
      report.current(cause);
    } finally {
      setPending(false);
      setConfirming(false);
    }
  }

  const action = status?.paused
    ? "Reopen new interviews"
    : "Pause new interviews";
  return (
    <section className="admin-admission" aria-labelledby="admission-title">
      <h2 id="admission-title">Interview availability</h2>
      {!status ? (
        <p role="status">Loading admission status…</p>
      ) : (
        <>
          <p role="status">
            New interviews are{" "}
            <strong>{status.paused ? "paused" : "open"}</strong>. In progress:{" "}
            {status.pending} preparing, {status.started} started (capacity{" "}
            {status.capacity}).
          </p>
          <p className="admin-note">
            Pausing blocks new starts only. Running interviews, report delivery
            and health checks continue. Last changed{" "}
            <time dateTime={status.changedAt}>
              {new Date(status.changedAt).toLocaleString()}
            </time>
            .
          </p>
          {confirming ? (
            <div className="admin-confirm">
              <button
                type="button"
                onClick={() => void change()}
                disabled={pending}
              >
                Confirm: {action.toLowerCase()}
              </button>
              <button
                type="button"
                onClick={() => setConfirming(false)}
                disabled={pending}
              >
                Cancel
              </button>
            </div>
          ) : (
            <button
              type="button"
              onClick={() => setConfirming(true)}
              disabled={pending}
            >
              {action}
            </button>
          )}
          <button
            type="button"
            onClick={() => setRefresh((value) => value + 1)}
            disabled={pending}
          >
            Refresh counts
          </button>
        </>
      )}
    </section>
  );
}

const number = new Intl.NumberFormat("en-US", { maximumFractionDigits: 8 });
function defaultFilters(): Filters {
  const end = new Date();
  const start = new Date(end.getTime() - 29 * 86400000);
  return {
    start: start.toISOString().slice(0, 10),
    end: end.toISOString().slice(0, 10),
    specialty: null,
  };
}

function Tools({
  client,
  paused,
  failure,
  lock,
  clearFailure,
}: {
  client: AdminClient;
  paused: boolean;
  failure: (error: unknown) => void;
  lock: (value: boolean) => void;
  clearFailure: () => void;
}) {
  const [email, setEmail] = useState("");
  const [code, setCode] = useState("");
  const [grantEmail, setGrantEmail] = useState("");
  const [grantState, setGrantState] = useState<
    "ready" | "pending" | "retry" | "done"
  >("ready");
  const [codePending, setCodePending] = useState(false);
  const [notice, setNotice] = useState("");
  const action = useRef<{ email: string; id: string } | null>(null);
  const codeBusy = useRef(false);
  const codeGeneration = useRef(0);
  const grantBusy = useRef(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    function clearOnDeparture() {
      codeGeneration.current += 1;
      setCode("");
      setEmail("");
    }
    window.addEventListener("pagehide", clearOnDeparture);
    return () => {
      alive.current = false;
      window.removeEventListener("pagehide", clearOnDeparture);
    };
  }, []);

  async function generate(event: FormEvent) {
    event.preventDefault();
    if (codeBusy.current) return;
    codeBusy.current = true;
    const generation = codeGeneration.current;
    clearFailure();
    setCodePending(true);
    setCode("");
    setNotice("");
    try {
      const value = await client.code(email);
      if (alive.current && generation === codeGeneration.current)
        setCode(value);
    } catch (error) {
      if (alive.current) failure(error);
    } finally {
      codeBusy.current = false;
      if (alive.current) setCodePending(false);
    }
  }
  async function grant(event: FormEvent) {
    event.preventDefault();
    if (grantBusy.current || grantState === "done") return;
    clearFailure();
    // Retain the exact recipient and key through ambiguous network failures.
    // A new intentional action is offered only after acknowledgement.
    action.current ??= { email: grantEmail, id: crypto.randomUUID() };
    const current = action.current;
    grantBusy.current = true;
    lock(true);
    setGrantState("pending");
    setNotice("");
    try {
      await client.grant(current.email, current.id);
      if (alive.current) {
        setGrantState("done");
        lock(false);
        setNotice("One extra interview granted.");
      }
    } catch (error) {
      if (alive.current) {
        if (error instanceof AdminError && error.status === 400) {
          action.current = null;
          setGrantState("ready");
          lock(false);
        } else setGrantState("retry");
        failure(error);
      }
    } finally {
      grantBusy.current = false;
    }
  }
  return (
    <div className="admin-tools">
      <form
        aria-labelledby="code-title"
        onSubmit={(event) => void generate(event)}
      >
        <h2 id="code-title">Sign-in codes</h2>
        <p>
          Generate a code for an invited email address. Leaving this view clears
          the code.
        </p>
        <label htmlFor="code-email">Email for sign-in code</label>
        <input
          id="code-email"
          type="email"
          autoComplete="off"
          maxLength={254}
          required
          value={email}
          disabled={codePending}
          onChange={(event) => {
            setEmail(event.target.value);
            setCode("");
          }}
        />
        <button type="submit" disabled={codePending}>
          {codePending ? "Generating…" : "Generate sign-in code"}
        </button>
        {code && (
          <p className="admin-result" role="status">
            Sign-in code: <strong>{code}</strong>{" "}
            <button
              type="button"
              onClick={() => {
                setCode("");
                setEmail("");
              }}
            >
              Clear code
            </button>
          </p>
        )}
      </form>
      {!paused && (
        <form
          aria-labelledby="grant-title"
          onSubmit={(event) => void grant(event)}
        >
          <h2 id="grant-title">Session grants</h2>
          <p>
            Give an extra interview to an invited participant who has already
            signed in.
          </p>
          <label htmlFor="grant-email">Email for extra interview</label>
          <input
            id="grant-email"
            type="email"
            autoComplete="off"
            maxLength={254}
            required
            value={grantEmail}
            disabled={grantState !== "ready"}
            onChange={(event) => setGrantEmail(event.target.value)}
          />
          <button
            type="submit"
            disabled={grantState === "pending" || grantState === "done"}
          >
            {grantState === "pending"
              ? "Granting…"
              : grantState === "retry"
                ? "Retry the same grant"
                : "Grant one more interview"}
          </button>
          {grantState === "retry" && (
            <p>
              Outcome not confirmed. Retry uses the same request ID and
              recipient.
            </p>
          )}
          {grantState === "done" && (
            <button
              type="button"
              onClick={() => {
                action.current = null;
                setGrantEmail("");
                setGrantState("ready");
                setNotice("");
              }}
            >
              Prepare another grant
            </button>
          )}
          {notice && (
            <p className="admin-result" role="status">
              {notice}
            </p>
          )}
        </form>
      )}
    </div>
  );
}

type DashboardProps = {
  preview?: boolean;
  paused?: boolean;
  client?: AdminClient;
  onAccessDenied?: () => void;
};

export function AdminDashboard(props: DashboardProps) {
  return <DashboardView key={props.preview ? "preview" : "live"} {...props} />;
}

function DashboardView({
  preview = false,
  paused = false,
  client: supplied,
  onAccessDenied,
}: DashboardProps) {
  const [client] = useState(() => supplied ?? createAdminClient());
  const synthetic = import.meta.env.DEV && preview;
  const [view, setView] = useState<"access" | "reports" | "admission">(
    synthetic || paused ? "reports" : "access",
  );
  const [draft, setDraft] = useState(defaultFilters);
  const [filters, setFilters] = useState(defaultFilters);
  const [data, setData] = useState<Dashboard | null>(null);
  const [error, setError] = useState<AdminError | null>(null);
  const [loading, setLoading] = useState(true);
  const [exporting, setExporting] = useState(false);
  const [retry, setRetry] = useState(0);
  const [grantLocked, setGrantLocked] = useState(false);
  const downloadBusy = useRef(false);
  const lifetime = useRef<AbortController | null>(null);
  useEffect(() => {
    if (view !== "reports") return;
    const abort = new AbortController();
    lifetime.current = abort;
    const load = async () => {
      // SHORTCOAT_ADMIN_SYNTHETIC_PREVIEW: Vite removes this branch and import in production.
      if (import.meta.env.DEV && preview)
        return parseDashboard((await import("./preview.json")).default);
      return client.metrics(filters, abort.signal);
    };
    void load()
      .then((value) => {
        if (!abort.signal.aborted) setData(value);
      })
      .catch((cause: unknown) => {
        if (!abort.signal.aborted)
          setError(cause instanceof AdminError ? cause : new AdminError(503));
      })
      .finally(() => {
        if (!abort.signal.aborted) setLoading(false);
      });
    return () => {
      abort.abort();
    };
  }, [client, filters, preview, retry, view]);

  function failure(cause: unknown) {
    const value = cause instanceof AdminError ? cause : new AdminError(503);
    setError(value);
    if (value.status === 401 || value.status === 403) {
      setData(null);
      lifetime.current?.abort();
    }
  }
  function beginReload() {
    setData(null);
    setError(null);
    setLoading(true);
    setExporting(false);
  }
  function openView(next: typeof view) {
    if (next === view || grantLocked) return;
    beginReload();
    setView(next);
  }
  async function download() {
    if (!data || downloadBusy.current) return;
    const abort = lifetime.current;
    downloadBusy.current = true;
    setExporting(true);
    setError(null);
    try {
      const blob = await client.export(data.filters, abort?.signal);
      if (abort?.signal.aborted) return;
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "shortcoat-aggregates.csv";
      link.hidden = true;
      document.body.appendChild(link);
      try {
        link.click();
      } finally {
        // Safari can cancel a download if its anchor or URL disappears in
        // the initiating task. Keep both alive briefly, then release them.
        window.setTimeout(() => {
          link.remove();
          URL.revokeObjectURL(url);
        }, 1000);
      }
    } catch (cause) {
      if (!abort?.signal.aborted) failure(cause);
    } finally {
      downloadBusy.current = false;
      if (!abort?.signal.aborted) setExporting(false);
    }
  }
  const denied = error?.status === 401 || error?.status === 403;
  const displayedFilters = synthetic && data ? data.filters : draft;
  useEffect(() => {
    if (denied) onAccessDenied?.();
  }, [denied, onAccessDenied]);
  return (
    <section className="content-page admin-page">
      <div className="admin-heading">
        <h1 id="page-title" tabIndex={-1}>
          Administration
        </h1>
        {!denied && !synthetic && (
          <nav className="admin-nav" aria-label="Dashboard sections">
            {(
              [
                ["access", paused ? "Invitations" : "Access & grants"],
                ["reports", "Reports & analytics"],
                ["admission", "Interview availability"],
              ] as const
            )
              .filter(([key]) => !paused || key !== "admission")
              .map(([key, label]) => (
                <button
                  key={key}
                  type="button"
                  aria-pressed={view === key}
                  disabled={grantLocked && key !== view}
                  onClick={() => openView(key)}
                >
                  {label}
                </button>
              ))}
          </nav>
        )}
      </div>
      {paused && (
        <p className="admin-banner" role="status">
          <strong>Interviews are paused.</strong> You can generate sign-in codes
          for invited students. They can sign in, but cannot start interviews.
        </p>
      )}
      {synthetic && (
        <p className="admin-banner">
          Synthetic development data. Filters, exports and pilot tools are
          disabled.
        </p>
      )}
      {error && (
        <div role="alert">
          <p>{error.message}</p>
          {denied
            ? onAccessDenied && (
                <button type="button" onClick={onAccessDenied}>
                  Check staff access
                </button>
              )
            : view === "reports" &&
              !data && (
                <button
                  type="button"
                  onClick={() => {
                    beginReload();
                    setRetry((value) => value + 1);
                  }}
                >
                  Reload metrics
                </button>
              )}
        </div>
      )}
      {!denied && view === "access" && (
        <Tools
          client={client}
          paused={paused}
          failure={failure}
          lock={setGrantLocked}
          clearFailure={() => setError(null)}
        />
      )}
      {!denied && !paused && view === "admission" && (
        <AdmissionPanel client={client} failure={failure} />
      )}
      {!denied && view === "reports" && (
        <>
          <form
            className="admin-filters"
            onSubmit={(event) => {
              event.preventDefault();
              if (synthetic) return;
              beginReload();
              setFilters({ ...draft });
            }}
          >
            <label>
              From (UTC)
              <input
                type="date"
                required
                value={displayedFilters.start}
                disabled={loading || synthetic}
                onChange={(event) =>
                  setDraft({ ...draft, start: event.target.value })
                }
              />
            </label>
            <label>
              Through (UTC)
              <input
                type="date"
                required
                value={displayedFilters.end}
                disabled={loading || synthetic}
                onChange={(event) =>
                  setDraft({ ...draft, end: event.target.value })
                }
              />
            </label>
            <label>
              Specialty
              <select
                value={displayedFilters.specialty ?? ""}
                disabled={loading || synthetic}
                onChange={(event) =>
                  setDraft({
                    ...draft,
                    specialty:
                      event.target.value === "internal-medicine"
                        ? "internal-medicine"
                        : event.target.value === "general-surgery"
                          ? "general-surgery"
                          : null,
                  })
                }
              >
                <option value="">All specialties</option>
                <option value="internal-medicine">Internal Medicine</option>
                <option value="general-surgery">General Surgery</option>
              </select>
            </label>
            <button type="submit" disabled={loading || synthetic}>
              Apply filters
            </button>
            {data && !paused && (
              <button
                className="admin-export"
                type="button"
                disabled={synthetic || exporting}
                onClick={() => void download()}
              >
                <svg
                  aria-hidden="true"
                  width="18"
                  height="18"
                  viewBox="0 0 24 24"
                  fill="none"
                  stroke="currentColor"
                  strokeWidth="1.8"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                >
                  <path d="M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4" />
                </svg>
                {exporting ? "Exporting…" : "Export aggregate CSV"}
              </button>
            )}
          </form>
          {loading && <p role="status">Loading aggregate metrics…</p>}
          {data && (
            <>
              <div className="admin-meta">
                <p>
                  Period: {data.filters.start} through {data.filters.end} UTC ·{" "}
                  {data.filters.specialty ?? "All specialties"}
                </p>
                <p>
                  Instruction version: <code>{data.instructionVersion}</code>
                </p>
                <p
                  className={
                    data.contentStatus === "draft" ? "admin-banner" : ""
                  }
                >
                  {data.contentStatus === "draft"
                    ? "Draft content in use"
                    : data.contentStatus === "reviewed"
                      ? "Content status: owner marked reviewed"
                      : "Content review status is unconfigured."}
                </p>
              </div>
              <Insights tables={data.tables} />
              <div className="admin-details-heading">
                <div>
                  <h2>Detailed reports</h2>
                  <p>Missing values appear as “Not available.”</p>
                </div>
                <form
                  className="admin-jump"
                  onSubmit={(event) => {
                    event.preventDefault();
                    const target =
                      event.currentTarget.querySelector("select")?.value;
                    if (target)
                      document.getElementById(`admin-${target}`)?.focus();
                  }}
                >
                  <select aria-label="Choose a report">
                    {data.tables.map((table) => (
                      <option value={table.id} key={table.id}>
                        {table.title}
                      </option>
                    ))}
                  </select>
                  <button type="submit">Go to table</button>
                </form>
              </div>
              <div className="admin-panels">
                {data.tables.map((table) => (
                  <section key={table.id} aria-labelledby={`admin-${table.id}`}>
                    <h3 tabIndex={-1} id={`admin-${table.id}`}>
                      {table.title}
                    </h3>
                    <p id={`note-${table.id}`} className="admin-note">
                      {table.note}
                    </p>
                    <div
                      className="admin-scroll"
                      role="region"
                      aria-label={table.title}
                      tabIndex={0}
                    >
                      <table aria-describedby={`note-${table.id}`}>
                        <thead>
                          <tr>
                            {table.columns.map((column) => (
                              <th key={column} scope="col">
                                {column}
                              </th>
                            ))}
                          </tr>
                        </thead>
                        <tbody>
                          {table.rows.length ? (
                            table.rows.map((row, index) => (
                              <tr key={index}>
                                {row.map((cell, col) => (
                                  <td key={col}>
                                    {cell === null
                                      ? "Not available"
                                      : typeof cell === "number"
                                        ? number.format(cell)
                                        : cell}
                                  </td>
                                ))}
                              </tr>
                            ))
                          ) : (
                            <tr>
                              <td colSpan={table.columns.length}>
                                No data for this period.
                              </td>
                            </tr>
                          )}
                        </tbody>
                      </table>
                    </div>
                  </section>
                ))}
              </div>
            </>
          )}
        </>
      )}
    </section>
  );
}
