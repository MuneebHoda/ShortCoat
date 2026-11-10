import { useEffect, useRef } from "react";
import { useLocation } from "react-router";

import type { AnalyticsClient } from "./client";

/** Observe declared journey steps only; never transmit the location or form values. */
export function NavigationAnalytics({
  client,
  enabled,
  signedIn,
}: {
  client: AnalyticsClient;
  enabled: boolean;
  signedIn: boolean;
}) {
  const { pathname } = useLocation();
  const lastSession = useRef<boolean | null>(null);
  const lastPath = useRef<string | null>(null);

  useEffect(() => {
    if (!enabled) return;
    if (lastSession.current === null || (signedIn && !lastSession.current)) {
      // Re-submit after sign-in so the server links the verified visitor and user.
      // This is still a visit: only the server may record sign-in success.
      void client.emit("visit");
    }
    lastSession.current = signedIn;
    if (lastPath.current !== pathname) {
      // /setup is a synthetic preview until the API-backed journey is wired.
      if (pathname === "/coming-soon") void client.emit("coming_soon_viewed");
    }
    lastPath.current = pathname;
  }, [client, enabled, pathname, signedIn]);

  return null;
}
