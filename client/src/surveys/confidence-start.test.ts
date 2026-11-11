import { afterEach, describe, expect, it, vi } from "vitest";
import { waitFor } from "@testing-library/react";
import { startResponse } from "../../tests/fixtures/interview";
import examples from "../../tests/fixtures/interview_protocol.json";
import { parseStartRequest } from "../interview/protocol";
import { createConfidenceStartClient } from "./confidence-start";

const startRequest = parseStartRequest(
  examples.cases.find((item) => item.name === "valid_startRequest")?.value,
);
afterEach(() => vi.unstubAllGlobals());

describe("optional pre-confidence linkage", () => {
  it("does not collect skipped answers or block a successful start", async () => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    const start = { start: vi.fn().mockResolvedValue(startResponse) };
    const client = createConfidenceStartClient(
      startRequest,
      null,
      vi.fn(),
      start,
    );
    expect(await client.start(new AbortController().signal)).toBe(
      startResponse,
    );
    expect(fetcher).not.toHaveBeenCalled();
  });

  it("links to the server ID and retries the same immutable submission", async () => {
    const fetcher = vi
      .fn()
      .mockRejectedValue(new Error("synthetic network failure"));
    vi.stubGlobal("fetch", fetcher);
    const failure = vi.fn();
    const start = { start: vi.fn().mockResolvedValue(startResponse) };
    const client = createConfidenceStartClient(startRequest, 2, failure, start);
    const signal = new AbortController().signal;
    await client.start(signal);
    await waitFor(() => expect(failure).toHaveBeenCalledOnce());
    await client.start(signal);
    await waitFor(() => expect(fetcher).toHaveBeenCalledTimes(2));
    const first = fetcher.mock.calls[0]?.[1] as RequestInit;
    const second = fetcher.mock.calls[1]?.[1] as RequestInit;
    expect(first.body).toBe(second.body);
    expect(JSON.parse(String(first.body))).toMatchObject({
      context: "pre_interview",
      interviewId: startResponse.interviewId,
      confidenceBefore: 2,
    });
  });

  it("never submits confidence for a failed start", async () => {
    const fetcher = vi.fn();
    vi.stubGlobal("fetch", fetcher);
    const start = {
      start: vi.fn().mockRejectedValue(new Error("synthetic start failure")),
    };
    const client = createConfidenceStartClient(startRequest, 5, vi.fn(), start);
    await expect(client.start(new AbortController().signal)).rejects.toThrow();
    expect(fetcher).not.toHaveBeenCalled();
  });
});
