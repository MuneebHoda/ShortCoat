import {
  useEffect,
  useRef,
  useState,
  type FormEvent,
  type ReactNode,
} from "react";

const panels = [
  {
    name: "Background",
    title: "A practice room for your path.",
    hint: "Start with the context for your interview.",
  },
  {
    name: "Format",
    title: "Find your focus. Set your pace.",
    hint: "Mix interview styles and choose the time you have.",
  },
  {
    name: "Personalise",
    title: "Make the conversation your own.",
    hint: "Add optional context, or keep things simple.",
  },
];

export function SetupProgress({ step }: { step: number }) {
  return (
    <ol className="journey-progress" aria-label="Interview setup progress">
      {["Preferences", "Documents", "Review", "Device check", "Interview"].map(
        (label, index) => (
          <li
            key={label}
            aria-current={step === index + 1 ? "step" : undefined}
          >
            <span aria-hidden="true">{index === 4 ? "→" : index + 1}</span>
            {label}
          </li>
        ),
      )}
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
}: {
  background: ReactNode;
  format: ReactNode;
  personalise: ReactNode;
  summary: ReactNode;
  onSubmit: (event: FormEvent<HTMLFormElement>) => void;
  validateFormat: () => boolean;
  completionLabel: string;
}) {
  const [panel, setPanel] = useState(0);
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
    if (panel === 1 && !validateFormat()) return;
    setPanel(panel + 1);
  }
  return (
    <div className="preference-workspace">
      <form onSubmit={submit} className="journey-form preference-form">
        <ol className="preference-tabs" aria-label="Preference sections">
          {panels.map((item, index) => (
            <li
              key={item.name}
              aria-current={panel === index ? "step" : undefined}
            >
              <span aria-hidden="true">
                {index < panel ? "✓" : `0${index + 1}`}
              </span>
              {item.name}
            </li>
          ))}
        </ol>
        <div className="preference-heading">
          <h2 ref={heading} tabIndex={-1}>
            {panels[panel]!.title}
          </h2>
          <p>{panels[panel]!.hint}</p>
        </div>
        <div className="preference-fields" key={panel}>
          {[background, format, personalise][panel]}
        </div>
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
            {panel === 2
              ? completionLabel
              : `Continue to ${panels[panel + 1]!.name.toLowerCase()}`}
          </button>
        </div>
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
  children,
}: {
  specialty: string;
  styles: readonly string[];
  minutes: number;
  confidence?: string;
  tailored?: boolean;
  children?: ReactNode;
}) {
  return (
    <aside
      className="session-summary setup-summary"
      aria-label="Your session summary"
    >
      <div className="summary-orbit" aria-hidden="true">
        <span />
        <span />
        <span />
      </div>
      <p className="eyebrow">Your practice room</p>
      <h2>
        A little preparation.
        <br />A clearer voice.
      </h2>
      <p className="summary-duration">
        <strong>{minutes}</strong> minutes of practice
      </p>
      <dl>
        <div>
          <dt>Specialty</dt>
          <dd>{specialty}</dd>
        </div>
        <div>
          <dt>Interview styles</dt>
          <dd>
            {styles.length ? styles.join(" · ") : "Choose at least one style"}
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
        {confidence !== undefined && (
          <div>
            <dt>Confidence</dt>
            <dd>{confidence || "Not answered"}</dd>
          </div>
        )}
      </dl>
      <p className="summary-footnote">
        Your camera stays off. You stay in control.
      </p>
      {children}
    </aside>
  );
}
