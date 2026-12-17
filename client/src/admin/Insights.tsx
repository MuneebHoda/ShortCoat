import type { CSSProperties } from "react";
import type { Cell, Dashboard } from "./api";
import "./insights.css";

const percent = new Intl.NumberFormat("en-US", {
  style: "percent",
  maximumFractionDigits: 1,
});

function count(value: Cell | undefined): value is number {
  return typeof value === "number" && Number.isSafeInteger(value) && value >= 0;
}

// The aggregate contract identifies columns by name. Never assume their order.
function project(tables: Dashboard["tables"], id: string, columns: string[]) {
  const table = tables.find((entry) => entry.id === id);
  if (!table) return [];
  const positions = columns.map((column) => table.columns.indexOf(column));
  if (positions.includes(-1)) return [];
  return table.rows.map((row) => positions.map((i) => row[i]));
}

function Summary({ rows }: { rows: Cell[][] }) {
  const metric = (name: string) => rows.find(([label]) => label === name);
  const started = metric("Started")?.[1];
  const completed = metric("Completed")?.[1];
  const [, rate, starts] = metric("Completion rate") ?? [];
  const [, seconds, samples] = metric("Average duration seconds") ?? [];
  const duration =
    typeof seconds === "number" && seconds >= 0 && count(samples) && samples > 0
      ? Math.round(seconds)
      : null;
  const metrics = [
    ["Interviews started", count(started) ? started : null, "M8 5v14l11-7z"],
    ["Completed", count(completed) ? completed : null, "M4 12l5 5L20 6"],
    [
      "Completion rate",
      typeof rate === "number" &&
      rate >= 0 &&
      rate <= 1 &&
      count(starts) &&
      starts > 0
        ? percent.format(rate)
        : null,
      "M5 19L19 5M5 7a2 2 0 1 0 4 0a2 2 0 1 0-4 0m10 10a2 2 0 1 0 4 0a2 2 0 1 0-4 0",
    ],
    [
      "Average duration",
      duration === null
        ? null
        : `${Math.floor(duration / 60)}m ${duration % 60}s`,
      "M12 3a9 9 0 1 0 0 18a9 9 0 1 0 0-18M12 7v5l3 2",
    ],
  ] as const;
  return (
    <dl className="insights-metrics">
      {metrics.map(([label, value, icon]) => (
        <div key={label}>
          <dt>
            <svg aria-hidden="true" viewBox="0 0 24 24">
              <path d={icon} />
            </svg>
            {label}
          </dt>
          <dd>{value ?? "Not available"}</dd>
        </div>
      ))}
    </dl>
  );
}

function Daily({ rows }: { rows: Cell[][] }) {
  // The service sends dates in ascending order. Keep the full series in the table.
  const days = rows.slice(-7);
  const complete =
    days.length > 0 &&
    days.every(
      ([date, started, completed]) =>
        typeof date === "string" &&
        /^\d{4}-\d{2}-\d{2}$/.test(date) &&
        count(started) &&
        count(completed) &&
        completed <= started,
    );
  const max = Math.max(
    1,
    ...days.map(([, started]) => (count(started) ? started : 0)),
  );
  return (
    <section className="insights-card insights-daily">
      <h2>Interview activity</h2>
      <p>
        {rows.length > 7 ? "Latest 7 reservation dates" : "By reservation date"}{" "}
        · UTC
      </p>
      {!complete ? (
        <p className="insights-empty">
          Daily counts unavailable for this selection.
        </p>
      ) : (
        <>
          <div className="insights-key" aria-hidden="true">
            <span>Started</span>
            <span>Completed</span>
          </div>
          <ol className="insights-days">
            {days.map(([date, started, completed]) => (
              <li
                key={date}
                aria-label={`${date}, ${started} started, ${completed} completed`}
              >
                <div aria-hidden="true">
                  {[started, completed].map((n, index) => (
                    <span
                      key={index}
                      style={
                        {
                          "--amount": `${(Number(n) / max) * 100}%`,
                        } as CSSProperties
                      }
                    >
                      <b>{n}</b>
                    </span>
                  ))}
                </div>
                <time dateTime={String(date)}>
                  {String(date).slice(5).replace("-", "/")}
                </time>
              </li>
            ))}
          </ol>
        </>
      )}
    </section>
  );
}

function Specialties({ rows }: { rows: Cell[][] }) {
  const total = rows[0]?.[2];
  const valid =
    count(total) &&
    total > 0 &&
    rows.every(
      ([name, n, denominator]) =>
        typeof name === "string" &&
        name.trim() &&
        count(n) &&
        denominator === total,
    ) &&
    rows.reduce((sum, [, n]) => sum + Number(n), 0) === total;
  const shares = valid
    ? rows
        .map(([name, n]) => ({
          name: String(name).replaceAll("-", " "),
          n: Number(n),
          share: Number(n) / total,
        }))
        .sort((a, b) => b.n - a.n)
    : [];
  return (
    <section className="insights-card">
      <h2>Specialty mix</h2>
      <p>Share of reservations</p>
      {!valid ? (
        <p className="insights-empty">
          No specialty breakdown for this selection.
        </p>
      ) : (
        <div className="insights-breakdown">
          <div className="insights-ring" aria-hidden="true">
            <svg viewBox="0 0 100 100">
              {shares.map(({ name, share }, index) => (
                <circle
                  key={name}
                  cx="50"
                  cy="50"
                  r="42"
                  pathLength="1"
                  strokeDasharray={`${share} 1`}
                  strokeDashoffset={
                    -shares
                      .slice(0, index)
                      .reduce((sum, entry) => sum + entry.share, 0)
                  }
                />
              ))}
            </svg>
            <strong>{total}</strong>
            <span>Total</span>
          </div>
          <ul>
            {shares.map(({ name, n, share }) => (
              <li key={name}>
                <span>{name}</span>
                <b>
                  {n} · {percent.format(share)}
                </b>
              </li>
            ))}
          </ul>
        </div>
      )}
    </section>
  );
}

export function Insights({ tables }: { tables: Dashboard["tables"] }) {
  return (
    <div className="admin-insights">
      <Summary
        rows={project(tables, "usage", [
          "Metric",
          "Value",
          "Denominator / samples",
        ])}
      />
      <Daily
        rows={project(tables, "daily", ["UTC date", "Started", "Completed"])}
      />
      <Specialties
        rows={project(tables, "specialties", [
          "Choice",
          "Reservations",
          "All reservations",
        ])}
      />
    </div>
  );
}
