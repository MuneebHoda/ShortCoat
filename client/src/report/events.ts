/** #40's existing public event contract. Never accepts report content or props. */
export type ReportEvent = "report_viewed" | "pdf_downloaded";
export type ReportEvents = (type: ReportEvent, interviewId: string) => void;

const uuid =
  /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

export function createReportEvents(
  fetcher: typeof fetch = (...args) => globalThis.fetch(...args),
): ReportEvents {
  return (type, interviewId) => {
    if (
      !uuid.test(interviewId) ||
      !["report_viewed", "pdf_downloaded"].includes(type)
    )
      return;
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 3000);
    void fetcher("/api/events", {
      method: "POST",
      credentials: "same-origin",
      redirect: "error",
      headers: { "Content-Type": "application/json" },
      signal: controller.signal,
      body: JSON.stringify({
        schemaVersion: 1,
        eventId: crypto.randomUUID(),
        type,
        interviewId,
        props: {},
      }),
    })
      .catch(() => undefined)
      .finally(() => clearTimeout(timeout));
  };
}
