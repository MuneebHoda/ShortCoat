import { useEffect, useRef, useState } from "react";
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

// An abstract activity illustration, never a microphone or audio-level meter.
export function VoicePresence({
  activity = "idle",
  className = "",
}: {
  activity?: VoiceActivity;
  className?: string;
}) {
  const element = useRef<HTMLDivElement>(null);
  const [visible, setVisible] = useState(
    () => document.visibilityState !== "hidden",
  );
  const [inView, setInView] = useState(true);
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
            const entry = entries.find(
              (item) => item.target === element.current,
            );
            if (entry) setInView(entry.isIntersecting);
          })
        : undefined;
    if (element.current) observer?.observe(element.current);
    return () => {
      active = false;
      document.removeEventListener("visibilitychange", visibility);
      observer?.disconnect();
    };
  }, []);
  const moving = !["idle", "paused", "ended"].includes(activity);
  return (
    <div
      className={`voice-presence ${className}`.trim()}
      ref={element}
      aria-hidden="true"
      data-activity={activity}
      data-motion={visible && inView && moving ? "running" : "paused"}
    >
      <div className="voice-presence-halo" />
      <div className="voice-presence-orbit voice-presence-orbit-one" />
      <div className="voice-presence-orbit voice-presence-orbit-two" />
      <div className="voice-presence-orbit voice-presence-orbit-three" />
      <div className="voice-presence-core">
        <svg viewBox="0 0 80 80" fill="none">
          <path d="M18 36v8m11-20v32m11-40v48m11-36v24m11-16v8" />
        </svg>
      </div>
      <span className="voice-presence-point voice-presence-point-one" />
      <span className="voice-presence-point voice-presence-point-two" />
    </div>
  );
}
