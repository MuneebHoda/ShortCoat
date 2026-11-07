import {
  useEffect,
  useImperativeHandle,
  useRef,
  useState,
  type Ref,
} from "react";
import { VoicePresence } from "../ui/VoicePresence";
import { useMotion } from "../ui/useMotion";

const styles = [
  {
    id: "traditional",
    name: "Traditional",
    prompt: "What sparked your interest in medicine?",
    response:
      "A fictional community project taught me to listen before solving a problem. Working with others made me want to keep developing those skills in medicine.",
    reflection: [
      "The example connects an experience to a motivation.",
      "Next step: add a specific moment and what you learned.",
    ],
  },
  {
    id: "behavioral",
    name: "Behavioral",
    prompt: "Tell me about a time you supported a team.",
    response:
      "In a fictional study group, our tasks were unclear. I suggested a check-in, helped divide the work and asked what support people needed. We left with a shared plan.",
    reflection: [
      "The example makes the applicant’s own actions visible.",
      "Next step: describe the outcome and what you learned.",
    ],
  },
  {
    id: "situational_ethics",
    name: "Situational/Ethics",
    prompt: "How would you approach a disagreement in a team?",
    response:
      "In this fictional situation, I would listen to each person, confirm our shared goal and discuss a next step. If we remained stuck, I would ask an appropriate supervisor for guidance.",
    reflection: [
      "The example shows listening before proposing a next step.",
      "Next step: say what information might change your approach.",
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
  pendingStart: boolean;
  run: number;
};
const initial: Preview = {
  style: 0,
  scene: 0,
  playing: false,
  complete: false,
  pendingStart: false,
  run: 0,
};
export type LandingStudioHandle = {
  startPreview: () => void;
};

export function LandingStudio({
  personaName,
  ref,
}: {
  personaName: string;
  ref?: Ref<LandingStudioHandle>;
}) {
  const [preview, setPreview] = useState(initial);
  const { enabled, reduced } = useMotion();
  const [inView, setInView] = useState(
    () => typeof IntersectionObserver !== "function",
  );
  const [pageVisible, setPageVisible] = useState(
    () =>
      typeof document === "undefined" || document.visibilityState !== "hidden",
  );
  const studio = useRef<HTMLElement>(null);
  const availability = useRef({
    active: false,
    inView,
    visible: pageVisible,
    enabled,
  });
  const sample = styles[preview.style];
  const canPlay = enabled && inView && pageVisible;

  // Reset the sequence when motion is disabled, so enabling it cannot autoplay.
  if (!enabled && (preview.playing || preview.pendingStart)) {
    setPreview((current) => ({
      ...current,
      playing: false,
      pendingStart: false,
    }));
  }
  useEffect(() => {
    availability.current.enabled = enabled;
  }, [enabled]);

  useImperativeHandle(ref, () => ({
    startPreview() {
      const current = availability.current;
      if (!current.active) return;
      setPreview((previous) => ({
        ...previous,
        scene: 0,
        playing: current.visible && current.inView && current.enabled,
        pendingStart: current.visible && !current.inView && current.enabled,
        complete: false,
        run: previous.run + 1,
      }));
      studio.current?.focus({ preventScroll: true });
      studio.current?.scrollIntoView?.({
        behavior: current.enabled ? "smooth" : "auto",
        block: "center",
      });
    },
  }));

  useEffect(() => {
    if (!preview.playing || !enabled) return;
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
  }, [preview, enabled]);

  useEffect(() => {
    let active = true;
    const currentAvailability = availability.current;
    currentAvailability.active = true;
    const pause = (clearPending = true) =>
      setPreview((current) =>
        current.playing || (clearPending && current.pendingStart)
          ? {
              ...current,
              playing: false,
              pendingStart: clearPending ? false : current.pendingStart,
            }
          : current,
      );
    const visibility = () => {
      if (!active) return;
      const visible = document.visibilityState !== "hidden";
      currentAvailability.visible = visible;
      setPageVisible(visible);
      if (!visible) pause();
    };
    document.addEventListener("visibilitychange", visibility);
    const observer =
      typeof IntersectionObserver === "function"
        ? new IntersectionObserver(
            (entries) => {
              if (!active) return;
              // A callback can batch several transitions for this target.
              const entry = entries.reduce<
                IntersectionObserverEntry | undefined
              >(
                (latest, item) =>
                  item.target === studio.current &&
                  (!latest || (item.time ?? 0) >= (latest.time ?? 0))
                    ? item
                    : latest,
                undefined,
              );
              if (!entry) return;
              currentAvailability.inView = entry.isIntersecting;
              setInView(entry.isIntersecting);
              if (!entry.isIntersecting) pause(false);
              else {
                const available = currentAvailability;
                setPreview((current) =>
                  current.pendingStart && available.visible && available.enabled
                    ? { ...current, playing: true, pendingStart: false }
                    : current,
                );
              }
            },
            { threshold: 0 },
          )
        : undefined;
    if (studio.current) observer?.observe(studio.current);
    return () => {
      active = false;
      currentAvailability.active = false;
      document.removeEventListener("visibilitychange", visibility);
      observer?.disconnect();
    };
  }, []);

  function scene(next: Scene) {
    setPreview((current) => ({
      ...current,
      scene: next,
      playing: false,
      pendingStart: false,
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
      pendingStart: false,
      complete: false,
      run: current.run + 1,
    }));
  }

  return (
    <section
      id="interview-sample"
      ref={studio}
      className={`studio${preview.playing ? " is-playing" : ""}${!enabled ? " is-reduced-motion" : ""}`}
      tabIndex={-1}
      aria-labelledby="studio-title"
    >
      <header className="studio-header">
        <div className="landing-studio-heading">
          <p className="studio-topline">Synthetic · 12-second sample</p>
          <h2 id="studio-title">Your practice room</h2>
          <p className="studio-persona-copy">
            <strong>{personaName}</strong> <span>AI Interviewer</span>
          </p>
        </div>
        <VoicePresence
          interactive
          ambient
          accent={preview.style}
          className="landing-studio-presence"
          activity={
            !preview.playing
              ? "idle"
              : preview.scene === 0
                ? "speaking"
                : preview.scene === 1
                  ? "listening"
                  : "thinking"
          }
        />
      </header>
      <div className="landing-conversation-stack">
        <div
          key={`${preview.style}-${preview.scene}-${preview.run}`}
          className="studio-scene"
          data-scene={
            preview.scene === 0
              ? "prompt"
              : preview.scene === 1
                ? "response"
                : "reflection"
          }
        >
          <h3>{scenes[preview.scene]}</h3>
          {preview.scene === 0 ? (
            <p className="studio-copy">“{sample.prompt}”</p>
          ) : preview.scene === 1 ? (
            <p className="studio-copy">“{sample.response}”</p>
          ) : (
            <div className="landing-studio-feedback">
              <p>Illustrative coaching · not an assessment</p>
              <ul>
                {sample.reflection.map((text) => (
                  <li key={text}>{text}</li>
                ))}
              </ul>
            </div>
          )}
        </div>
      </div>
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
            aria-label={style.name}
            onClick={() =>
              setPreview((current) => ({
                ...initial,
                style: index,
                run: current.run + 1,
              }))
            }
          >
            {style.id === "situational_ethics" ? (
              <>
                <span>Situational/</span>
                <wbr />
                <span>Ethics</span>
              </>
            ) : (
              style.name
            )}
          </button>
        ))}
      </div>
      <div className="studio-progress" role="group" aria-label="Sample scenes">
        {scenes.map((label, index) => (
          <button
            type="button"
            key={label}
            aria-current={preview.scene === index ? "step" : undefined}
            onClick={() => scene(index as Scene)}
          >
            {label}
          </button>
        ))}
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
            aria-label="Pause preview"
            onClick={() =>
              setPreview((current) => ({ ...current, playing: false }))
            }
          >
            Pause
          </button>
        ) : (
          <button
            type="button"
            aria-label="Play preview"
            onClick={() => play()}
            disabled={!canPlay}
          >
            Play
          </button>
        )}
        <button
          type="button"
          onClick={() => scene((preview.scene + 1) as Scene)}
          disabled={preview.scene === 2}
        >
          Next
        </button>
        <button
          type="button"
          aria-label="Replay preview"
          onClick={() => play(true)}
        >
          Replay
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
            : preview.pendingStart
              ? "Ready to play when the sample is visible."
              : "Paused."}
      </p>
      <p className="studio-footnote">
        {!enabled
          ? `${reduced ? "Reduced motion is on." : "Motion is off."} Use Next and Back to explore. `
          : ""}
        Fictional sample, not faculty questions or an assessment. No sound,
        recording or live AI.
      </p>
    </section>
  );
}
