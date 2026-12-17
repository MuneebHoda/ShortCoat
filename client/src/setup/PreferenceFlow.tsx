import {
  useEffect,
  useId,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";
import { VoicePresence } from "../ui/VoicePresence";

const panels = [
  {
    name: "Background",
    title: "Choose your interview context",
  },
  {
    name: "Format",
    title: "Choose your practice mix",
  },
  {
    name: "Optional details",
    title: "Add optional context",
  },
];

export function SetupProgress({ step }: { step: number }) {
  const current = step <= 3 ? 1 : step - 2;
  return (
    <ol className="journey-progress" aria-label="Interview setup progress">
      {["Setup", "Device check", "Interview"].map((label, index) => (
        <li
          key={label}
          aria-current={current === index + 1 ? "step" : undefined}
        >
          <span aria-hidden="true">{index + 1}</span>
          {label}
        </li>
      ))}
    </ol>
  );
}

export function PreferenceFlow({
  background,
  format,
  personalise,
  summary,
  onSubmit,
  validateFormat,
  completionLabel,
  backgroundExtra,
  onStandard,
  busy = false,
  feedback,
}: {
  background: ReactNode;
  format: ReactNode;
  personalise: ReactNode;
  summary: ReactNode;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  validateFormat: () => boolean;
  completionLabel: string;
  onStandard?: () => void;
  busy?: boolean;
  feedback?: ReactNode;
  /** Secondary content shown after the Background panel's primary action. */
  backgroundExtra?: ReactNode;
}) {
  const [panel, setPanel] = useState(0);
  const headingId = useId();
  const heading = useRef<HTMLHeadingElement>(null);
  const previous = useRef(panel);
  useEffect(() => {
    if (previous.current !== panel) heading.current?.focus();
    previous.current = panel;
  }, [panel]);
  function submit(event: FormEvent<HTMLFormElement>) {
    if (panel === 2) {
      onSubmit(event);
      return;
    }
    event.preventDefault();
    if (busy || (panel === 1 && !validateFormat())) return;
    if (panel === 1 && onStandard) {
      onStandard();
      return;
    }
    setPanel(panel + 1);
  }
  const formatAction = onStandard
    ? "Continue to device check"
    : "Add optional details";
  const action = ["Continue to format", formatAction, completionLabel][panel];
  return (
    <div className="preference-workspace">
      <form
        onSubmit={submit}
        className="journey-form preference-form"
        aria-labelledby={headingId}
      >
        <fieldset
          className="preference-controls"
          disabled={busy}
          aria-busy={busy}
        >
          <ol className="preference-tabs" aria-label="Preference sections">
            {panels.map((item, index) => (
              <li
                key={item.name}
                aria-current={panel === index ? "step" : undefined}
              >
                {index < panel ? (
                  <button
                    type="button"
                    onClick={() => setPanel(index)}
                    aria-label={`Edit ${item.name.toLowerCase()}`}
                  >
                    <span aria-hidden="true">✓</span>
                    {item.name}
                  </button>
                ) : (
                  <span className="preference-tab-label">
                    <span aria-hidden="true">{index + 1}</span>
                    {item.name}
                  </span>
                )}
              </li>
            ))}
          </ol>
          <div className="preference-heading">
            <h2 ref={heading} id={headingId} tabIndex={-1}>
              {panels[panel]!.title}
            </h2>
          </div>
          <div className="preference-fields" key={panel}>
            {[background, format, personalise][panel]}
          </div>
          {feedback}
          <div className="journey-actions preference-actions">
            {panel > 0 && (
              <button
                className="button button-outline"
                type="button"
                onClick={() => setPanel(panel - 1)}
              >
                Back to {panels[panel - 1]!.name.toLowerCase()}
              </button>
            )}
            <button className="button" type="submit">
              {busy ? "Preparing setup…" : action}
              <span aria-hidden="true">→</span>
            </button>
          </div>
          {panel === 1 && onStandard && (
            <button
              type="button"
              className="preference-optional"
              onClick={() => {
                if (validateFormat()) setPanel(2);
              }}
            >
              Add optional details
            </button>
          )}
          {panel === 0 && backgroundExtra && (
            <div className="preference-extra">{backgroundExtra}</div>
          )}
        </fieldset>
      </form>
      {summary}
    </div>
  );
}

export function SessionSummary({
  specialty,
  styles,
  minutes,
  confidence,
  tailored = false,
  camera = false,
  showPresence = true,
  children,
}: {
  specialty: string;
  styles: readonly string[];
  minutes: number;
  confidence?: string;
  tailored?: boolean;
  camera?: boolean;
  showPresence?: boolean;
  children?: ReactNode;
}) {
  const [expanded, setExpanded] = useState(false);
  const detailsId = useId();
  return (
    <aside
      className={`session-summary setup-summary${expanded ? " session-summary-expanded" : ""}`}
      aria-label="Your session summary"
    >
      {showPresence && (
        <VoicePresence
          className="summary-presence"
          ambient
          accent={styles.length}
        />
      )}
      <div className="summary-heading">
        <h2>Your practice session</h2>
      </div>
      <p className="summary-brief">
        <strong>
          {minutes}
          <span> min</span>
        </strong>
        <span> · {specialty}</span>
      </p>
      <button
        type="button"
        className="summary-toggle"
        aria-expanded={expanded}
        aria-controls={detailsId}
        onClick={() => setExpanded(!expanded)}
      >
        {expanded ? "Hide session details" : "Show session details"}
      </button>
      <div id={detailsId} className="session-summary-details">
        <dl>
          <div>
            <dt>Interview styles</dt>
            <dd>
              {styles.length ? (
                <ul className="summary-style-list">
                  {styles.map((style) => (
                    <li key={style}>
                      <span aria-hidden="true">✓</span> {style}
                    </li>
                  ))}
                </ul>
              ) : (
                "Choose at least one style"
              )}
            </dd>
          </div>
          <div>
            <dt>Program context</dt>
            <dd>
              {tailored
                ? "Your supplied program facts"
                : "Specialty-level practice"}
            </dd>
          </div>
          {confidence && (
            <div>
              <dt>Confidence</dt>
              <dd>{confidence}</dd>
            </div>
          )}
        </dl>
        <p className="summary-footnote">
          {camera
            ? "Camera feedback on: analyzed only in your browser, never sent."
            : "Your camera stays off."}
        </p>
      </div>
      {children && <div className="session-summary-extra">{children}</div>}
    </aside>
  );
}
