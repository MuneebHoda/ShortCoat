import { useEffect, useRef, useState } from "react";

const styles = [
  {
    id: "traditional",
    name: "Traditional",
    focus: "Your story, clearly told.",
    prompt: "What sparked your interest in medicine?",
    response:
      "Helping organise a fictional community project showed me how much I enjoy listening, solving problems and working with others. I want to keep developing those skills in medicine.",
    reflection: [
      "The example connects an experience to a motivation.",
      "A useful next step: add one specific moment and explain what you learned.",
    ],
  },
  {
    id: "behavioral",
    name: "Behavioral",
    focus: "Show how you approach a challenge.",
    prompt: "Tell me about a time you supported a team.",
    response:
      "In a fictional study group, our tasks had become unclear. I suggested a short check-in, helped divide the work and asked everyone what support they needed. We left with a shared plan.",
    reflection: [
      "The example makes the applicant’s own actions visible.",
      "A useful next step: describe the outcome and what you would carry forward.",
    ],
  },
  {
    id: "situational_ethics",
    name: "Situational/Ethics",
    focus: "Make your reasoning visible.",
    prompt: "How would you approach a disagreement in a team?",
    response:
      "In this fictional situation, I would first listen to each person’s concerns, check that we understood the shared goal and discuss a practical next step. If we remained stuck, I would ask an appropriate supervisor for guidance.",
    reflection: [
      "The example shows listening before proposing a next step.",
      "A useful next step: explain what information might change your approach.",
    ],
  },
] as const;
const scenes = ["Prompt", "Example response", "Reflection"] as const;
type Scene = 0 | 1 | 2;
type Preview = {
  style: number;
  scene: Scene;
  playing: boolean;
  complete: boolean;
  run: number;
};
const initial: Preview = {
  style: 0,
  scene: 0,
  playing: false,
  complete: false,
  run: 0,
};
const motionQuery = "(prefers-reduced-motion: reduce)";

function reducedMotion(): boolean {
  return (
    typeof window !== "undefined" &&
    typeof window.matchMedia === "function" &&
    window.matchMedia(motionQuery).matches
  );
}

export function LandingStudio({ personaName }: { personaName: string }) {
  const [preview, setPreview] = useState(initial);
  const [reduced, setReduced] = useState(reducedMotion);
  const [inView, setInView] = useState(true);
  const [pageVisible, setPageVisible] = useState(
    () =>
      typeof document === "undefined" || document.visibilityState !== "hidden",
  );
  const studio = useRef<HTMLElement>(null);
  const sample = styles[preview.style];
  const canPlay = !reduced && inView && pageVisible;

  useEffect(() => {
    if (!preview.playing) return;
    const { run, scene, style } = preview;
    let active = true;
    const timer = window.setTimeout(() => {
      if (!active) return;
      setPreview((current) => {
        if (
          !current.playing ||
          current.run !== run ||
          current.scene !== scene ||
          current.style !== style
        )
          return current;
        return current.scene === 2
          ? { ...current, playing: false, complete: true }
          : { ...current, scene: (current.scene + 1) as Scene };
      });
    }, 4000);
    return () => {
      active = false;
      window.clearTimeout(timer);
    };
  }, [preview]);

  useEffect(() => {
    let active = true;
    const pause = () =>
      setPreview((current) =>
        current.playing ? { ...current, playing: false } : current,
      );
    const visibility = () => {
      if (!active) return;
      const visible = document.visibilityState !== "hidden";
      setPageVisible(visible);
      if (!visible) pause();
    };
    document.addEventListener("visibilitychange", visibility);
    const media =
      typeof window.matchMedia === "function"
        ? window.matchMedia(motionQuery)
        : undefined;
    const motion = (event: MediaQueryListEvent) => {
      if (!active) return;
      setReduced(event.matches);
      if (event.matches) pause();
    };
    media?.addEventListener("change", motion);
    const observer =
      typeof IntersectionObserver === "function"
        ? new IntersectionObserver(
            (entries) => {
              if (!active) return;
              const entry = entries.find(
                (item) => item.target === studio.current,
              );
              if (!entry) return;
              setInView(entry.isIntersecting);
              if (!entry.isIntersecting) pause();
            },
            { threshold: 0 },
          )
        : undefined;
    if (studio.current) observer?.observe(studio.current);
    return () => {
      active = false;
      document.removeEventListener("visibilitychange", visibility);
      media?.removeEventListener("change", motion);
      observer?.disconnect();
    };
  }, []);

  function scene(next: Scene) {
    setPreview((current) => ({
      ...current,
      scene: next,
      playing: false,
      complete: false,
      run: current.run + 1,
    }));
  }
  function play(replay = false) {
    if (!canPlay) {
      if (replay) scene(0);
      return;
    }
    setPreview((current) => ({
      ...current,
      scene: replay || current.complete ? 0 : current.scene,
      playing: true,
      complete: false,
      run: current.run + 1,
    }));
  }

  return (
    <section
      id="interview-sample"
      ref={studio}
      className={`studio${preview.playing ? " is-playing" : ""}${reduced ? " is-reduced-motion" : ""}`}
      tabIndex={-1}
      aria-labelledby="studio-title"
    >
      <div className="studio-topline">
        <span className="studio-live-label">Interactive preview</span>
        <span>12-second sample</span>
      </div>
      <h2 id="studio-title">Inside your practice room</h2>
      <div
        className="studio-styles"
        role="group"
        aria-label="Sample interview style"
      >
        {styles.map((style, index) => (
          <button
            key={style.id}
            type="button"
            aria-pressed={preview.style === index}
            onClick={() =>
              setPreview((current) => ({
                ...initial,
                style: index,
                run: current.run + 1,
              }))
            }
          >
            {style.name}
          </button>
        ))}
      </div>
      <div className="studio-persona">
        <div className="studio-avatar" aria-hidden="true">
          <svg viewBox="0 0 56 56" fill="none">
            <circle cx="28" cy="28" r="27" />
            <circle cx="28" cy="20" r="7" />
            <path d="M15 43c0-8 5-13 13-13s13 5 13 13M23 32l5 6 5-6" />
          </svg>
        </div>
        <div>
          <strong>{personaName}</strong>
          <span>AI Interviewer</span>
        </div>
        <svg className="studio-wave" viewBox="0 0 120 40" aria-hidden="true">
          {[10, 18, 30, 20, 36, 24, 14, 28, 38, 20, 12, 24].map(
            (height, index) => (
              <rect
                key={index}
                x={index * 10 + 2}
                y={(40 - height) / 2}
                width="4"
                height={height}
                rx="2"
              />
            ),
          )}
        </svg>
      </div>
      <div className="studio-progress" role="group" aria-label="Sample scenes">
        {scenes.map((label, index) => (
          <button
            type="button"
            key={label}
            aria-current={preview.scene === index ? "step" : undefined}
            onClick={() => scene(index as Scene)}
          >
            <span aria-hidden="true">{index + 1}</span>
            {label}
          </button>
        ))}
      </div>
      <div className="studio-scene">
        <p className="studio-scene-label">{sample.focus}</p>
        <h3>{scenes[preview.scene]}</h3>
        {preview.scene === 0 ? (
          <p className="studio-copy">“{sample.prompt}”</p>
        ) : preview.scene === 1 ? (
          <p className="studio-copy">“{sample.response}”</p>
        ) : (
          <div className="studio-feedback">
            <p>Illustrative coaching · not an assessment</p>
            <ul>
              {sample.reflection.map((text) => (
                <li key={text}>{text}</li>
              ))}
            </ul>
          </div>
        )}
      </div>
      <div className="studio-controls">
        <button
          type="button"
          onClick={() => scene((preview.scene - 1) as Scene)}
          disabled={preview.scene === 0}
        >
          Back
        </button>
        {preview.playing ? (
          <button
            type="button"
            onClick={() =>
              setPreview((current) => ({ ...current, playing: false }))
            }
          >
            Pause preview
          </button>
        ) : (
          <button type="button" onClick={() => play()} disabled={!canPlay}>
            Play preview
          </button>
        )}
        <button
          type="button"
          onClick={() => scene((preview.scene + 1) as Scene)}
          disabled={preview.scene === 2}
        >
          Next
        </button>
        <button type="button" onClick={() => play(true)}>
          Replay preview
        </button>
      </div>
      <p
        className="studio-status"
        role="status"
        aria-live="polite"
        aria-atomic="true"
      >
        {sample.name}: {scenes[preview.scene]}, step {preview.scene + 1} of 3.{" "}
        {preview.playing
          ? "Preview playing."
          : preview.complete
            ? "Preview complete."
            : "Step through at your own pace."}
      </p>
      <p className="studio-footnote">
        {reduced ? "Reduced motion is on. Use Next and Back to explore. " : ""}
        Fictional examples, not faculty questions or generated feedback. No
        sound, recording or live AI.
      </p>
    </section>
  );
}
