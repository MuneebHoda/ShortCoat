import {
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent,
} from "react";
import { useMotion } from "./useMotion";
import type { Sculpture } from "./sculpture";
import "./voice-presence.css";

export type VoiceActivity =
  | "idle"
  | "listening"
  | "speaking"
  | "thinking"
  | "paused"
  | "connecting"
  | "reconnecting"
  | "ended";

function SculptureFallback() {
  const id = useId().replaceAll(":", "");
  return (
    <svg
      className="sculpture-fallback"
      viewBox="0 0 320 280"
      fill="none"
      aria-hidden="true"
    >
      <defs>
        <radialGradient id={`${id}-body`} cx=".26" cy=".22" r=".85">
          <stop stopColor="#b1e4ff" />
          <stop offset=".24" stopColor="#408aff" />
          <stop offset=".58" stopColor="#245ee9" />
          <stop offset="1" stopColor="#09265d" />
        </radialGradient>
        <linearGradient
          id={`${id}-ribbon`}
          x1="45"
          y1="45"
          x2="270"
          y2="235"
          gradientUnits="userSpaceOnUse"
        >
          <stop stopColor="#e0f6ff" />
          <stop offset=".35" stopColor="#77c6ff" />
          <stop offset=".65" stopColor="#234cc7" />
          <stop offset="1" stopColor="#acdfff" />
        </linearGradient>
      </defs>
      <path
        className="sculpture-fallback-body"
        d="M159 46C208 35 252 73 252 122C252 168 227 221 177 229C123 240 72 213 67 165C60 121 100 57 159 46Z"
        fill={`url(#${id}-body)`}
      />
      <ellipse
        className="sculpture-fallback-ribbon"
        cx="160"
        cy="138"
        rx="129"
        ry="48"
        transform="rotate(-32 160 138)"
        stroke={`url(#${id}-ribbon)`}
        strokeWidth="7"
      />
      <ellipse
        className="sculpture-fallback-ribbon"
        cx="160"
        cy="138"
        rx="119"
        ry="42"
        transform="rotate(51 160 138)"
        stroke={`url(#${id}-ribbon)`}
        strokeWidth="4"
      />
    </svg>
  );
}

// An abstract activity illustration. It never receives sound levels or applicant content.
export function VoicePresence({
  activity = "idle",
  className = "",
  ambient = false,
  interactive = false,
  variant = "sculpture",
  accent = 0,
}: {
  activity?: VoiceActivity;
  className?: string;
  ambient?: boolean;
  interactive?: boolean;
  variant?: "sculpture" | "static";
  accent?: number;
}) {
  const { enabled } = useMotion();
  const element = useRef<HTMLDivElement>(null);
  const canvas = useRef<HTMLCanvasElement>(null);
  const renderer = useRef<Sculpture | null>(null);
  const [visible, setVisible] = useState(
    () => document.visibilityState !== "hidden",
  );
  const [inView, setInView] = useState(
    () => typeof IntersectionObserver !== "function",
  );
  const owner = useRef(0);
  const [status, setStatus] = useState<"loading" | "ready" | "fallback">(
    "loading",
  );
  const [failed, setFailed] = useState(false);
  const attachCanvas = useCallback((node: HTMLCanvasElement | null) => {
    canvas.current = node;
    if (node) setStatus("loading");
  }, []);
  const [yaw, setYaw] = useState(0);
  const [pulse, setPulse] = useState(0);
  const pose = useRef({ yaw: 0, pitch: 0 });
  const drag = useRef<{
    id: number;
    x: number;
    y: number;
    yaw: number;
    pitch: number;
    moved: boolean;
  } | null>(null);
  const permitted = enabled && visible && inView;
  const moving =
    permitted &&
    !["paused", "ended"].includes(activity) &&
    (ambient || activity !== "idle");
  const eligible =
    enabled &&
    variant !== "static" &&
    !failed &&
    typeof WebGL2RenderingContext !== "undefined";
  const latest = useRef({ active: permitted, moving, activity, accent });

  useEffect(() => {
    let active = true;
    const visibility = () => {
      if (active) setVisible(document.visibilityState !== "hidden");
    };
    document.addEventListener("visibilitychange", visibility);
    const observer =
      typeof IntersectionObserver === "function"
        ? new IntersectionObserver((entries) => {
            if (!active) return;
            // A callback can batch several transitions for this target.
            const entry = entries.reduce<IntersectionObserverEntry | undefined>(
              (latest, item) =>
                item.target === element.current &&
                (!latest || (item.time ?? 0) >= (latest.time ?? 0))
                  ? item
                  : latest,
              undefined,
            );
            if (entry) setInView(entry.isIntersecting);
          })
        : undefined;
    if (element.current) observer?.observe(element.current);
    return () => {
      active = false;
      observer?.disconnect();
      document.removeEventListener("visibilitychange", visibility);
    };
  }, []);

  useEffect(() => {
    latest.current = { active: permitted, moving, activity, accent };
    renderer.current?.update(latest.current);
    if (!permitted) drag.current = null;
  }, [permitted, moving, activity, accent]);

  useEffect(
    () => () => {
      owner.current += 1;
      renderer.current?.dispose();
      renderer.current = null;
    },
    [eligible],
  );

  useEffect(() => {
    if (!eligible || !permitted || !canvas.current || renderer.current) return;
    let active = true;
    const generation = owner.current;
    const target = canvas.current;
    const current = () => generation === owner.current;
    const fail = () => {
      if (current()) {
        setFailed(true);
        setStatus("fallback");
      }
    };
    // Only first-party assets load, and no GPU is initialized while hidden/offscreen.
    void import("./sculpture").then(({ createSculpture }) => {
      if (!active || !current()) return;
      try {
        const instance = createSculpture(target, fail, () => {
          if (current()) setStatus("ready");
        });
        renderer.current = instance;
        instance.orient(pose.current.yaw, pose.current.pitch);
        instance.update(latest.current);
      } catch {
        fail();
      }
    }, fail);
    return () => {
      active = false;
    };
  }, [eligible, permitted]);

  function rotate(nextYaw: number, nextPitch = pose.current.pitch) {
    pose.current = {
      yaw: nextYaw % (Math.PI * 2),
      pitch: Math.max(-0.6, Math.min(0.6, nextPitch)),
    };
    setYaw(pose.current.yaw);
    renderer.current?.orient(pose.current.yaw, pose.current.pitch);
  }
  function ripple() {
    if (!permitted) return;
    setPulse((previous) => previous + 1);
    renderer.current?.ripple();
  }
  function reset() {
    drag.current = null;
    pose.current = { yaw: 0, pitch: 0 };
    setYaw(0);
    setPulse(0);
    renderer.current?.reset();
  }
  function pointerDown(event: PointerEvent<HTMLDivElement>) {
    if (!interactive || !permitted || !event.isPrimary || event.button !== 0)
      return;
    drag.current = {
      id: event.pointerId,
      x: event.clientX,
      y: event.clientY,
      ...pose.current,
      moved: false,
    };
    event.currentTarget.setPointerCapture?.(event.pointerId);
  }
  function pointerMove(event: PointerEvent<HTMLDivElement>) {
    if (!interactive || !permitted) return;
    const current = drag.current;
    if (current && current.id === event.pointerId) {
      const dx = event.clientX - current.x;
      const dy = event.clientY - current.y;
      if (Math.hypot(dx, dy) > 6) current.moved = true;
      rotate(current.yaw + dx * 0.008, current.pitch + dy * 0.004);
    } else if (event.pointerType === "mouse") {
      const rect = event.currentTarget.getBoundingClientRect();
      renderer.current?.point(
        ((event.clientX - rect.left) / rect.width) * 2 - 1,
        ((event.clientY - rect.top) / rect.height) * 2 - 1,
      );
    }
  }
  function finish(event: PointerEvent<HTMLDivElement>, cancelled: boolean) {
    const current = drag.current;
    drag.current = null;
    if (event.currentTarget.hasPointerCapture?.(event.pointerId))
      event.currentTarget.releasePointerCapture(event.pointerId);
    if (!cancelled && current?.id === event.pointerId && !current.moved)
      ripple();
  }
  const rendered = eligible ? status : "fallback";
  return (
    <div
      className={`voice-presence ${interactive ? "voice-playground" : ""} ${className}`.trim()}
      ref={element}
      aria-hidden={interactive ? undefined : true}
      data-activity={activity}
      data-motion={moving ? "running" : "paused"}
      data-renderer={rendered}
      data-rotation={yaw}
      data-ripple={pulse}
      style={{ "--sculpture-angle": `${yaw}rad` } as CSSProperties}
    >
      <div
        className="sculpture-surface"
        aria-hidden="true"
        onPointerDown={pointerDown}
        onPointerMove={pointerMove}
        onPointerUp={(event) => finish(event, false)}
        onPointerCancel={(event) => finish(event, true)}
        onLostPointerCapture={() => {
          drag.current = null;
        }}
        onPointerLeave={() => renderer.current?.point(0, 0)}
      >
        <div className="sculpture-light" />
        <SculptureFallback />
        {eligible && (
          <canvas
            ref={attachCanvas}
            className="sculpture-canvas"
            aria-hidden="true"
          />
        )}
        <div className="sculpture-shadow" />
      </div>
      {interactive && (
        <div
          className="sculpture-tools"
          role="group"
          aria-label="Sculpture controls"
        >
          <button
            type="button"
            aria-label="Rotate sculpture"
            onClick={() => rotate(pose.current.yaw + Math.PI / 4)}
          >
            Rotate <span aria-hidden="true">↻</span>
          </button>
          <button
            type="button"
            aria-label="Ripple sculpture"
            disabled={!permitted || rendered !== "ready"}
            onClick={ripple}
          >
            Ripple <span aria-hidden="true">◌</span>
          </button>
          <button type="button" aria-label="Reset sculpture" onClick={reset}>
            Reset
          </button>
        </div>
      )}
    </div>
  );
}
