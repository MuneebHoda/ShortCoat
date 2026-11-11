import { afterEach, describe, expect, it, vi } from "vitest";

import {
  getSurveyStatus,
  submitSurvey,
  SurveyError,
  type SurveyPayload,
} from "./api";

const submissionId = "273b23ba-27fd-4e49-91b9-742b6c2189a2";
const interviewId = "d909da34-7d21-4346-9bb1-27f85b0362cf";
const nextEligibleAt = "2027-02-11T12:30:00Z";
const payload: SurveyPayload = {
  schemaVersion: 1,
  submissionId,
  context: "coming_soon",
  wouldPay: "maybe",
};
function response(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
function mockResponse(value: unknown, status = 200) {
  const fetcher = vi.fn().mockResolvedValue(response(value, status));
  vi.stubGlobal("fetch", fetcher);
  return fetcher;
}
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
});

describe("bounded survey API", () => {
  it("uses only same-origin no-store requests with the exact status query", async () => {
    const fetcher = mockResponse({
      schemaVersion: 1,
      canSubmit: false,
      nextEligibleAt,
    });
    const result = await getSurveyStatus({
      context: "post_report",
      interviewId,
    });
    expect(result.canSubmit).toBe(false);
    expect(result.nextEligibleAt).toBe(nextEligibleAt);
    const [path, options] = fetcher.mock.calls[0];
    expect(path).toBe(
      `/api/survey?context=post_report&interviewId=${interviewId}`,
    );
    expect(options).toMatchObject({
      method: "GET",
      credentials: "same-origin",
      cache: "no-store",
      redirect: "error",
    });
    expect(options.headers).not.toHaveProperty("Origin");
    expect(options).not.toHaveProperty("body");
  });

  it.each(["accepted", "duplicate", "skipped"] as const)(
    "accepts strict %s responses for a nullable partial submission",
    async (code) => {
      const fetcher = mockResponse({ schemaVersion: 1, code, nextEligibleAt });
      const partial: SurveyPayload = {
        schemaVersion: 1,
        submissionId,
        context: "post_report",
        interviewId,
        realism: 3,
        usefulness: null,
      };
      expect((await submitSurvey(partial)).code).toBe(code);
      expect(fetcher.mock.calls[0][0]).toBe("/api/survey");
      expect(fetcher.mock.calls[0][1]).toMatchObject({
        method: "POST",
        credentials: "same-origin",
        cache: "no-store",
        redirect: "error",
      });
      expect(JSON.parse(fetcher.mock.calls[0][1].body)).toEqual(partial);
    },
  );

  it.each([
    { schemaVersion: 1, submissionId, context: "pre_interview" },
    {
      schemaVersion: 1,
      submissionId,
      context: "coming_soon",
      wouldPay: null,
      priceBand: null,
    },
    {
      schemaVersion: 1,
      submissionId,
      context: "post_report",
      interviewId,
      usefulness: null,
    },
  ] as SurveyPayload[])("does not send all-empty forms", async (empty) => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    expect((await submitSurvey(empty)).code).toBe("skipped");
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("supports the pre-confidence adapter without any unrelated fields", async () => {
    const fetcher = mockResponse({
      schemaVersion: 1,
      code: "accepted",
      nextEligibleAt: null,
    });
    await submitSurvey({
      schemaVersion: 1,
      submissionId,
      context: "pre_interview",
      confidenceBefore: 4,
    });
    expect(
      Object.keys(JSON.parse(fetcher.mock.calls[0][1].body)).sort(),
    ).toEqual(["confidenceBefore", "context", "schemaVersion", "submissionId"]);
  });

  it.each([
    { ...payload, submissionId: "not-a-uuid" },
    { ...payload, confidenceBefore: 3 },
    { ...payload, priceBand: "100" },
    { ...payload, wouldPay: "sometimes" },
    { ...payload, interviewId },
    { ...payload, email: "synthetic@example.test" },
    { ...payload, context: "unknown" },
    { ...payload, context: "pre_interview", confidenceBefore: 6 },
    { ...payload, context: "post_report", interviewId: "not-a-report" },
  ])("rejects out-of-contract requests without sending", async (input) => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    await expect(submitSurvey(input as SurveyPayload)).rejects.toMatchObject({
      code: "invalid_message",
    });
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([
    [400, "invalid_message"],
    [401, "unauthorized"],
    [403, "forbidden"],
    [404, "not_found"],
    [409, "conflict"],
    [429, "rate_limited"],
    [503, "unavailable"],
  ] as const)(
    "validates HTTP %s and its bounded error body",
    async (status, code) => {
      mockResponse({ schemaVersion: 1, code, nextEligibleAt }, status);
      await expect(submitSurvey(payload)).rejects.toMatchObject({
        code,
        nextEligibleAt,
      });
    },
  );

  it.each([
    { schemaVersion: 2, canSubmit: true, nextEligibleAt: null },
    { schemaVersion: 1, canSubmit: "true", nextEligibleAt: null },
    {
      schemaVersion: 1,
      canSubmit: true,
      nextEligibleAt: "2027-02-30T12:30:00Z",
    },
    { schemaVersion: 1, canSubmit: true, nextEligibleAt: null, extra: true },
    { schemaVersion: 1, canSubmit: true },
  ])("fails closed on invalid status data", async (value) => {
    mockResponse(value);
    await expect(
      getSurveyStatus({ context: "coming_soon" }),
    ).rejects.toMatchObject({ code: "invalid_response" });
  });

  it.each([
    [200, { schemaVersion: 1, code: "unknown", nextEligibleAt: null }],
    [
      200,
      { schemaVersion: 1, code: "accepted", nextEligibleAt: null, extra: true },
    ],
    [429, { schemaVersion: 1, code: "unavailable", nextEligibleAt: null }],
    [
      503,
      { schemaVersion: 1, code: "unavailable", nextEligibleAt: "tomorrow" },
    ],
    [500, { schemaVersion: 1, code: "unavailable", nextEligibleAt: null }],
  ])(
    "rejects unknown or mismatched result contracts",
    async (status, value) => {
      mockResponse(value, status);
      await expect(submitSurvey(payload)).rejects.toMatchObject({
        code: "invalid_response",
      });
    },
  );

  it("rejects oversized, malformed, duplicate-key and wrong-content responses", async () => {
    for (const raw of [
      " ".repeat(4097),
      "{",
      '{"schemaVersion":1,"canSubmit":false,"canSubmit":true,"nextEligibleAt":null}',
    ]) {
      vi.stubGlobal(
        "fetch",
        vi.fn().mockResolvedValue(
          new Response(raw, {
            headers: { "Content-Type": "application/json" },
          }),
        ),
      );
      await expect(
        getSurveyStatus({ context: "coming_soon" }),
      ).rejects.toBeInstanceOf(SurveyError);
    }
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(new Response("<html>Unavailable</html>")),
    );
    await expect(
      getSurveyStatus({ context: "coming_soon" }),
    ).rejects.toMatchObject({ code: "invalid_response" });
  });

  it("rejects redirects rather than treating them as eligibility", async () => {
    const redirected = response({
      schemaVersion: 1,
      canSubmit: true,
      nextEligibleAt: null,
    });
    Object.defineProperty(redirected, "redirected", { value: true });
    vi.stubGlobal("fetch", vi.fn().mockResolvedValue(redirected));
    await expect(
      getSurveyStatus({ context: "coming_soon" }),
    ).rejects.toMatchObject({ code: "invalid_response" });
  });

  it("bounds a stalled fetch at ten seconds even if fetch ignores abort", async () => {
    vi.useFakeTimers();
    const fetcher = vi.fn().mockReturnValue(new Promise(() => undefined));
    vi.stubGlobal("fetch", fetcher);
    const operation = getSurveyStatus({ context: "coming_soon" });
    const assertion = expect(operation).rejects.toMatchObject({
      code: "network",
    });
    await vi.advanceTimersByTimeAsync(10_000);
    await assertion;
    expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
    expect(vi.getTimerCount()).toBe(0);
  });

  it("bounds a stalled response stream and supports caller cancellation", async () => {
    vi.useFakeTimers();
    const cancel = vi.fn();
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue(
        new Response(new ReadableStream({ cancel }), {
          headers: { "Content-Type": "application/json" },
        }),
      ),
    );
    const operation = getSurveyStatus({ context: "coming_soon" });
    const assertion = expect(operation).rejects.toMatchObject({
      code: "network",
    });
    await vi.advanceTimersByTimeAsync(10_000);
    await assertion;
    expect(cancel).toHaveBeenCalled();
    const controller = new AbortController();
    controller.abort();
    await expect(
      submitSurvey(payload, controller.signal),
    ).rejects.toMatchObject({ code: "network" });
  });
});
