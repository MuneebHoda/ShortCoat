import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import type { SurveyPayload, SurveyTarget } from "./api";
import { useSurvey } from "./use-survey";

const reportA = "d909da34-7d21-4346-9bb1-27f85b0362cf";
const reportB = "6ed4e295-472c-46c9-91cd-53c4b6415ae1";
const submissionId = "273b23ba-27fd-4e49-91b9-742b6c2189a2";
const eligible = { schemaVersion: 1, canSubmit: true, nextEligibleAt: null };
const accepted = { schemaVersion: 1, code: "accepted", nextEligibleAt: null };
function response(value: unknown) {
  return new Response(JSON.stringify(value), {
    headers: { "Content-Type": "application/json" },
  });
}
function payload(id: string): SurveyPayload {
  return {
    schemaVersion: 1,
    submissionId,
    context: "post_report",
    interviewId: id,
    usefulness: 4,
  };
}
function hook() {
  return renderHook(
    ({ target }: { target: SurveyTarget }) => useSurvey(target),
    {
      initialProps: {
        target: {
          context: "post_report",
          interviewId: reportA,
        } as SurveyTarget,
      },
    },
  );
}
afterEach(() => vi.unstubAllGlobals());

describe("survey target isolation", () => {
  it("aborts a pending status and ignores a late result on target change", async () => {
    let finish!: (value: Response) => void;
    const fetcher = vi
      .fn()
      .mockReturnValueOnce(
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
      )
      .mockResolvedValueOnce(response({ ...eligible, canSubmit: false }));
    vi.stubGlobal("fetch", fetcher);
    const { result, rerender } = hook();
    rerender({ target: { context: "post_report", interviewId: reportB } });
    expect(fetcher.mock.calls[0][1].signal.aborted).toBe(true);
    expect(result.current.state.phase).toBe("loading");
    await waitFor(() =>
      expect(result.current.state).toMatchObject({
        phase: "ready",
        status: { canSubmit: false },
      }),
    );
    await act(async () => finish(response(eligible)));
    expect(result.current.state).toMatchObject({
      phase: "ready",
      status: { canSubmit: false },
    });
  });

  it("aborts a pending POST, permits the new target, and ignores the old completion", async () => {
    let finish!: (value: Response) => void;
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(response(eligible))
      .mockReturnValueOnce(
        new Promise<Response>((resolve) => {
          finish = resolve;
        }),
      )
      .mockResolvedValueOnce(response(eligible))
      .mockResolvedValueOnce(response(accepted));
    vi.stubGlobal("fetch", fetcher);
    const { result, rerender } = hook();
    await waitFor(() => expect(result.current.state.phase).toBe("ready"));
    let oldRequest!: Promise<void>;
    act(() => {
      oldRequest = result.current.send(payload(reportA));
    });
    rerender({ target: { context: "post_report", interviewId: reportB } });
    expect(fetcher.mock.calls[1][1].signal.aborted).toBe(true);
    expect(result.current.state.phase).toBe("loading");
    await waitFor(() => expect(result.current.state.phase).toBe("ready"));
    expect(result.current.frozen).toBe(false);
    await act(async () => {
      finish(response(accepted));
      await oldRequest;
    });
    expect(result.current.state.phase).toBe("ready");
    await act(async () => result.current.send(payload(reportB)));
    expect(JSON.parse(fetcher.mock.calls[3][1].body).interviewId).toBe(reportB);
    expect(result.current.state.phase).toBe("done");
  });

  it("discards a failed attempt on target change and refuses old-target payloads", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(response(eligible))
      .mockRejectedValueOnce(new TypeError("synthetic"))
      .mockResolvedValueOnce(response(eligible))
      .mockResolvedValueOnce(response(accepted));
    vi.stubGlobal("fetch", fetcher);
    const { result, rerender } = hook();
    await waitFor(() => expect(result.current.state.phase).toBe("ready"));
    await act(async () => result.current.send(payload(reportA)));
    expect(result.current.frozen).toBe(true);
    const staleSend = result.current.send;
    rerender({ target: { context: "post_report", interviewId: reportB } });
    expect(result.current.state.phase).toBe("loading");
    await waitFor(() => expect(result.current.state.phase).toBe("ready"));
    await act(async () => {
      await staleSend(payload(reportA));
      await result.current.send(payload(reportA));
    });
    expect(fetcher).toHaveBeenCalledTimes(3);
    await act(async () => result.current.send(payload(reportB)));
    expect(JSON.parse(fetcher.mock.calls[3][1].body).interviewId).toBe(reportB);
  });

  it("keeps a same-target retryStatus attempt byte-identical and frozen", async () => {
    const fetcher = vi
      .fn()
      .mockResolvedValueOnce(response(eligible))
      .mockRejectedValueOnce(new TypeError("synthetic"))
      .mockResolvedValueOnce(response({ ...accepted, code: "duplicate" }));
    vi.stubGlobal("fetch", fetcher);
    const { result, rerender } = hook();
    await waitFor(() => expect(result.current.state.phase).toBe("ready"));
    await act(async () => result.current.send(payload(reportA)));
    const firstBody = fetcher.mock.calls[1][1].body;
    rerender({ target: { context: "post_report", interviewId: reportA } });
    expect(result.current.frozen).toBe(true);
    act(() => result.current.retryStatus());
    await waitFor(() => expect(result.current.state.phase).toBe("done"));
    expect(fetcher.mock.calls[2][1].body).toBe(firstBody);
    expect(fetcher.mock.calls[2][1].method).toBe("POST");
  });

  it("isolates context changes as well as interview ID changes", async () => {
    const fetcher = vi
      .fn()
      .mockImplementation(() => Promise.resolve(response(eligible)));
    vi.stubGlobal("fetch", fetcher);
    const { result, rerender } = hook();
    await waitFor(() => expect(result.current.state.phase).toBe("ready"));
    act(() => result.current.close());
    rerender({ target: { context: "coming_soon" } });
    expect(result.current.state.phase).toBe("loading");
    await waitFor(() => expect(result.current.state.phase).toBe("ready"));
    expect(fetcher.mock.calls[1][0]).toBe("/api/survey?context=coming_soon");
  });
});
