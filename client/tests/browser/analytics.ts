import { expect, type Request } from "@playwright/test";

import type { ClientEventType } from "../../src/analytics/client";

/** Allow only the declared content-free browser analytics envelope. */
export function readAnalyticsType(request: Request): ClientEventType {
  const url = new URL(request.url());
  expect(url.pathname).toBe("/api/events");
  expect(url.search).toBe("");
  expect(request.method()).toBe("POST");
  expect(request.headers()["content-type"]).toBe("application/json");
  const body: unknown = request.postDataJSON();
  expect(body).toEqual({
    schemaVersion: 1,
    eventId: expect.stringMatching(
      /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/,
    ),
    type: expect.stringMatching(
      /^(visit|setup_started|coming_soon_specialty_tapped|coming_soon_viewed)$/,
    ),
    props: {},
  });
  return (body as { type: ClientEventType }).type;
}
