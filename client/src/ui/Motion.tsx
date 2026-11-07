import { useCallback, useState, type ReactNode } from "react";
import { MotionContext, useMotion } from "./useMotion";

// Deliberately scoped to this mounted application: never browser storage.
export function MotionProvider({ children }: { children: ReactNode }) {
  const [allowed, setAllowed] = useState(true);
  const toggle = useCallback(() => setAllowed((previous) => !previous), []);
  return (
    <MotionContext.Provider value={{ allowed, toggle }}>
      {children}
    </MotionContext.Provider>
  );
}

export function MotionToggle() {
  const { enabled, reduced, forcedColors, toggle } = useMotion();
  return (
    <button
      type="button"
      className="motion-toggle"
      role="switch"
      aria-label="Motion"
      aria-checked={enabled}
      disabled={reduced || forcedColors}
      title={
        reduced || forcedColors
          ? "Follows your system accessibility preference"
          : "Turn decorative motion on or off"
      }
      onClick={toggle}
    >
      <span className="motion-toggle-track" aria-hidden="true">
        <span />
      </span>
      Motion <span>{enabled ? "on" : "off"}</span>
    </button>
  );
}
