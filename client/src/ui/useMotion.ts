import {
  createContext,
  useCallback,
  useContext,
  useSyncExternalStore,
} from "react";

export const MotionContext = createContext({ allowed: true, toggle: () => {} });

function usePreference(query: string) {
  const subscribe = useCallback(
    (notify: () => void) => {
      const media = window.matchMedia?.(query);
      media?.addEventListener("change", notify);
      return () => media?.removeEventListener("change", notify);
    },
    [query],
  );
  const snapshot = useCallback(
    () => window.matchMedia?.(query).matches ?? false,
    [query],
  );
  return useSyncExternalStore(subscribe, snapshot, () => false);
}

export function useMotion() {
  const { allowed, toggle } = useContext(MotionContext);
  const reduced = usePreference("(prefers-reduced-motion: reduce)");
  const forcedColors = usePreference("(forced-colors: active)");
  return {
    enabled: allowed && !reduced && !forcedColors,
    reduced,
    forcedColors,
    toggle,
  };
}
