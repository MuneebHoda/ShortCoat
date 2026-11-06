import { useLayoutEffect, useRef, useState, type FormEvent } from "react";
import { Link } from "react-router";

import {
  comingSoonSpecialties,
  setupSpecialties,
  setupStyles,
  type Confidence,
  type SetupSpecialty,
  type SetupStyle,
} from "./options";
import "./setup.css";

export function SetupForm({
  previewHref = "/setup/cv-review",
}: {
  previewHref?: string;
}) {
  const [specialty, setSpecialty] =
    useState<SetupSpecialty>("internal-medicine");
  const [styles, setStyles] = useState<SetupStyle[]>(() =>
    setupStyles.map((style) => style.id),
  );
  const [minutes, setMinutes] = useState<15 | 30>(15);
  const [confidence, setConfidence] = useState<Confidence | null>(null);
  const [styleError, setStyleError] = useState(false);
  const [previewed, setPreviewed] = useState(false);
  const firstStyle = useRef<HTMLInputElement>(null);
  const summaryHeading = useRef<HTMLHeadingElement>(null);

  useLayoutEffect(() => {
    if (previewed) summaryHeading.current?.focus();
  }, [previewed]);

  function toggleStyle(id: SetupStyle) {
    const next = styles.includes(id)
      ? styles.filter((style) => style !== id)
      : [...styles, id];
    setStyles(next);
    if (next.length) setStyleError(false);
    setPreviewed(false);
  }

  function preview(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!styles.length) {
      setStyleError(true);
      setPreviewed(false);
      firstStyle.current?.focus();
      return;
    }
    setPreviewed(true);
  }

  return (
    <section className="setup-experience" aria-labelledby="page-title">
      <header className="setup-intro">
        <p className="setup-eyebrow">The practice room / Setup</p>
        <h1 id="page-title" tabIndex={-1}>
          Make practice <em>your own.</em>
        </h1>
        <p>
          Choose a focus, find your pace, and make a little room to prepare.
        </p>
        <div className="setup-preview-note">
          <span aria-hidden="true" className="setup-preview-mark">
            i
          </span>
          <p>
            <strong>Synthetic setup preview.</strong> Explore the choices below.
            Nothing is saved and no interview will start.
          </p>
        </div>
      </header>

      <div className="setup-workspace">
        <form className="setup-form" onSubmit={preview} noValidate>
          <fieldset
            className="setup-fieldset"
            aria-describedby="specialty-hint"
          >
            <legend>
              <span className="setup-step" aria-hidden="true">
                01
              </span>
              Your specialty
            </legend>
            <p id="specialty-hint" className="setup-hint">
              Where would you like to focus?
            </p>
            <div className="setup-specialties">
              {setupSpecialties.map((item) => (
                <label className="setup-choice setup-specialty" key={item.id}>
                  <input
                    type="radio"
                    name="specialty"
                    value={item.id}
                    checked={specialty === item.id}
                    onChange={() => {
                      setSpecialty(item.id);
                      setPreviewed(false);
                    }}
                  />
                  <span>{item.name}</span>
                </label>
              ))}
            </div>
            {specialty === "general-surgery" && (
              <p className="setup-availability-note">
                General Surgery is selectable for this preview only. Its
                interview content is coming soon.
              </p>
            )}
            <div className="setup-coming-soon">
              <p>More specialties, on the way</p>
              <ul>
                {comingSoonSpecialties.map((name) => (
                  <li key={name}>
                    <label>
                      <input
                        type="radio"
                        name="specialty"
                        aria-label={name}
                        disabled
                      />
                      <span>{name}</span>
                      <span className="setup-unavailable">Coming soon</span>
                    </label>
                  </li>
                ))}
              </ul>
            </div>
          </fieldset>

          <fieldset
            className="setup-fieldset"
            aria-describedby={
              styleError ? "style-hint style-error" : "style-hint"
            }
            aria-invalid={styleError || undefined}
          >
            <legend>
              <span className="setup-step" aria-hidden="true">
                02
              </span>
              Interview style
            </legend>
            <p id="style-hint" className="setup-hint">
              Mix your styles. Choose at least one.
            </p>
            <div className="setup-styles">
              {setupStyles.map((style, index) => (
                <label className="setup-choice setup-style" key={style.id}>
                  <input
                    ref={index === 0 ? firstStyle : undefined}
                    type="checkbox"
                    name="styles"
                    value={style.id}
                    checked={styles.includes(style.id)}
                    onChange={() => toggleStyle(style.id)}
                    aria-describedby={`${style.id}-hint${styleError ? " style-error" : ""}`}
                    aria-labelledby={`${style.id}-title`}
                    aria-invalid={styleError || undefined}
                  />
                  <span>
                    <span
                      className="setup-choice-title"
                      id={`${style.id}-title`}
                    >
                      {style.name}
                    </span>
                    <span
                      className="setup-choice-description"
                      id={`${style.id}-hint`}
                    >
                      {style.description}
                    </span>
                  </span>
                </label>
              ))}
            </div>
            {styleError && (
              <p id="style-error" role="alert" className="setup-error">
                Choose at least one interview style.
              </p>
            )}
          </fieldset>

          <fieldset className="setup-fieldset" aria-describedby="duration-hint">
            <legend>
              <span className="setup-step" aria-hidden="true">
                03
              </span>
              Time to practice
            </legend>
            <p id="duration-hint" className="setup-hint">
              A focused session or a little more room to settle in.
            </p>
            <div className="setup-durations">
              {([15, 30] as const).map((duration) => (
                <label className="setup-choice setup-duration" key={duration}>
                  <input
                    type="radio"
                    name="duration"
                    value={duration}
                    checked={minutes === duration}
                    onChange={() => {
                      setMinutes(duration);
                      setPreviewed(false);
                    }}
                    aria-label={`${duration} minutes`}
                  />
                  <span>
                    <strong>{duration}</strong> minutes
                  </span>
                </label>
              ))}
            </div>
          </fieldset>

          <fieldset
            className="setup-fieldset setup-confidence"
            aria-describedby="confidence-hint confidence-scale"
          >
            <legend>
              <span className="setup-step" aria-hidden="true">
                04
              </span>
              How confident do you feel about residency interviews?
            </legend>
            <p id="confidence-hint" className="setup-hint">
              Optional. A moment to check in with yourself.
            </p>
            <div className="setup-confidence-scale">
              {([1, 2, 3, 4, 5] as const).map((level) => (
                <label
                  className="setup-choice setup-confidence-choice"
                  key={level}
                >
                  <input
                    type="radio"
                    name="confidence"
                    value={level}
                    checked={confidence === level}
                    onChange={() => {
                      setConfidence(level);
                      setPreviewed(false);
                    }}
                  />
                  <span>{level}</span>
                </label>
              ))}
            </div>
            <p id="confidence-scale" className="setup-scale-labels">
              <span>Less confident</span>
              <span>More confident</span>
            </p>
            <button
              className="setup-clear"
              type="button"
              disabled={confidence === null}
              onClick={() => {
                setConfidence(null);
                setPreviewed(false);
              }}
            >
              Leave unanswered
            </button>
          </fieldset>

          <div className="setup-actions">
            <button className="button setup-submit" type="submit">
              Preview my setup <span aria-hidden="true">→</span>
            </button>
            <p>A preview of your choices. No sign-in or documents needed.</p>
          </div>
          {previewed && (
            <p role="status" className="setup-success">
              Your setup preview is ready. Nothing has been saved or started.
            </p>
          )}
        </form>

        <aside
          className="setup-summary"
          aria-labelledby="setup-summary-heading"
        >
          <p className="setup-eyebrow">At a glance</p>
          <h2 id="setup-summary-heading" tabIndex={-1} ref={summaryHeading}>
            Your setup
          </h2>
          <p className="setup-summary-duration">
            <span className="setup-change" key={minutes}>
              {minutes}
            </span>
            <span>minutes of practice</span>
          </p>
          <dl>
            <div>
              <dt>Specialty</dt>
              <dd>
                {setupSpecialties.find((item) => item.id === specialty)?.name}
              </dd>
            </div>
            <div>
              <dt>Interview styles</dt>
              <dd>
                {styles.length
                  ? setupStyles
                      .filter((style) => styles.includes(style.id))
                      .map((style) => style.name)
                      .join(" · ")
                  : "Choose at least one style"}
              </dd>
            </div>
            <div>
              <dt>Confidence</dt>
              <dd className="setup-change" key={confidence}>
                {confidence === null ? "Not answered" : `${confidence} of 5`}
              </dd>
            </div>
          </dl>
          <div className="setup-summary-note">
            <span className="setup-rule" aria-hidden="true" />
            <p>
              A little preparation.
              <br />
              <strong>A more considered conversation.</strong>
            </p>
          </div>
          <p className="setup-summary-footnote">
            Your choices stay on this page and clear when you leave.
          </p>
          <Link className="setup-next-preview" to={previewHref}>
            Preview CV review <span aria-hidden="true">↗</span>
          </Link>
        </aside>
      </div>
    </section>
  );
}
