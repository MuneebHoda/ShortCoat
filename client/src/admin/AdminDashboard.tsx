import { useEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";
import {
  AdminError,
  createAdminClient,
  parseDashboard,
  type AdminClient,
  type Admission,
  type Dashboard,
  type Filters,
} from "./api";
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
    <section className="admin-tools" aria-labelledby="admission-title">
      <h2 id="admission-title">Release admission</h2>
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
  failure,
  lock,
  clearFailure,
}: {
  client: AdminClient;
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
  const grantBusy = useRef(false);
  const alive = useRef(true);
  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
    };
  }, []);

  async function generate(event: FormEvent) {
    event.preventDefault();
    if (codeBusy.current) return;
    codeBusy.current = true;
    clearFailure();
    setCodePending(true);
    setCode("");
    setNotice("");
    try {
      const value = await client.code(email);
      if (alive.current) setCode(value);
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
    <section className="admin-tools" aria-labelledby="tools-title">
      <h2 id="tools-title">Pilot tools</h2>
      <p>
        Invited emails only. Grant recipients must already have signed in. Codes
        are shown only in this view.
      </p>
      <form onSubmit={(event) => void generate(event)}>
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
          <p role="status">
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
      <form onSubmit={(event) => void grant(event)}>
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
            Outcome not confirmed. Retry uses the same request ID and recipient.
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
      </form>
      {notice && <p role="status">{notice}</p>}
    </section>
  );
}

export function AdminDashboard({
  preview = false,
  client,
}: {
  preview?: boolean;
  client?: AdminClient;
}) {
  return (
    <DashboardView
      key={preview ? "preview" : "live"}
      preview={preview}
      client={client}
    />
  );
}

function DashboardView({
  preview = false,
  client: supplied,
}: {
  preview?: boolean;
  client?: AdminClient;
}) {
  const [client] = useState(() => supplied ?? createAdminClient());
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
  const synthetic = import.meta.env.DEV && preview;

  useEffect(() => {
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
  }, [client, filters, preview, retry]);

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
  return (
    <section className="content-page admin-page">
      <p className="eyebrow">Staff area</p>
      <h1 id="page-title" tabIndex={-1}>
        Pilot dashboard
      </h1>
      <p className="page-intro">
        Content-free pilot aggregates. Missing values are shown as “Not
        available.”
      </p>
      {synthetic && (
        <p className="admin-banner">
          Synthetic development data. Filters, exports and pilot tools are
          disabled.
        </p>
      )}
      <form
        className="admin-filters"
        onSubmit={(event) => {
          event.preventDefault();
          if (grantLocked || synthetic) return;
          beginReload();
          setFilters({ ...draft });
        }}
      >
        <label>
          From (UTC)
          <input
            type="date"
            required
            value={draft.start}
            disabled={loading || synthetic || grantLocked}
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
            value={draft.end}
            disabled={loading || synthetic || grantLocked}
            onChange={(event) =>
              setDraft({ ...draft, end: event.target.value })
            }
          />
        </label>
        <label>
          Specialty
          <select
            value={draft.specialty ?? ""}
            disabled={loading || synthetic || grantLocked}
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
        <button type="submit" disabled={loading || synthetic || grantLocked}>
          Apply filters
        </button>
      </form>
      {loading && <p role="status">Loading aggregate metrics…</p>}
      {error && (
        <div role="alert">
          <p>{error.message}</p>
          {error.status === 401 ? (
            <Link to="/sign-in">Sign in</Link>
          ) : (
            error.status !== 403 &&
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
            )
          )}
        </div>
      )}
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
            <p className={data.contentStatus === "draft" ? "admin-banner" : ""}>
              {data.contentStatus === "draft"
                ? "Draft content in use"
                : data.contentStatus === "reviewed"
                  ? "Content status: owner marked reviewed"
                  : "Content review status is unconfigured."}
            </p>
            <button
              type="button"
              disabled={synthetic || exporting}
              onClick={() => void download()}
            >
              {exporting ? "Exporting…" : "Export aggregate CSV"}
            </button>
          </div>
          <div className="admin-panels">
            {data.tables.map((table) => (
              <section key={table.id} aria-labelledby={`admin-${table.id}`}>
                <h2 id={`admin-${table.id}`}>{table.title}</h2>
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
          {!synthetic && (
            <>
              <AdmissionPanel client={client} failure={failure} />
              <Tools
                client={client}
                failure={failure}
                lock={setGrantLocked}
                clearFailure={() => setError(null)}
              />
            </>
          )}
        </>
      )}
    </section>
  );
}
