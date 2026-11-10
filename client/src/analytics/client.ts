/** Content-free browser events. Identity and lifecycle authority stay on the server. */
export const clientEventTypes = [
  "visit",
  "setup_started",
  "coming_soon_specialty_tapped",
  "coming_soon_viewed",
] as const;

export type ClientEventType = (typeof clientEventTypes)[number];

export interface AnalyticsClient {
  emit(type: ClientEventType): Promise<void>;
}

const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const maximumPending = 32;
const requestTimeoutMs = 3000;

export function createAnalyticsClient(
  fetcher: typeof fetch = (...args) => globalThis.fetch(...args),
  identifier: () => string = () => crypto.randomUUID(),
): AnalyticsClient {
  let tail = Promise.resolve();
  let pending = 0;

  return {
    emit(type) {
      if (!clientEventTypes.includes(type) || pending >= maximumPending) {
        return Promise.resolve();
      }
      let eventId: string;
      try {
        eventId = identifier();
      } catch {
        return Promise.resolve();
      }
      if (!uuid.test(eventId)) return Promise.resolve();
      // No caller-supplied props, URLs, identity, error objects or page text enter JSON.
      const body = JSON.stringify({
        schemaVersion: 1,
        eventId,
        type,
        props: {},
      });
      pending += 1;
      tail = tail.then(async () => {
        const controller = new AbortController();
        const timeout = setTimeout(() => controller.abort(), requestTimeoutMs);
        try {
          // Serialize requests so the first response establishes the visitor cookie.
          // No response body or failure diagnostic is consumed or logged.
          await fetcher("/api/events", {
            method: "POST",
            credentials: "same-origin",
            headers: { "Content-Type": "application/json" },
            body,
            signal: controller.signal,
          });
        } catch {
          // Best-effort metadata must not interrupt the student journey.
        } finally {
          clearTimeout(timeout);
          pending -= 1;
        }
      });
      return tail;
    },
  };
}
