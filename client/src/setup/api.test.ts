import { describe, expect, it, vi } from "vitest";

import {
  createSetupClient,
  parseReviewResponse,
  SetupError,
  type SetupConfiguration,
} from "./api";

const setupId = "11111111-1111-4111-8111-111111111111";
const configuration: SetupConfiguration = {
  specialty: "internal-medicine",
  applicantType: "img",
  programType: "community",
  styles: ["traditional"],
  targetMinutes: 15,
};
const privateCanary = "SYNTHETIC_DOCUMENT_CONTENT_DO_NOT_LOG";
function review() {
  return {
    setupId,
    cvProfile: {
      education: [
        {
          id: "education_1",
          degree: "Medical degree",
          institution: "Synthetic University",
          years: null,
          honors: [],
        },
      ],
      experiences: [],
      research: { publicationsCount: 0, presentationsCount: null, topics: [] },
      awards: [],
      skillsAndLanguages: [],
      interests: ["Gardening"],
      gapsOrTransitions: [],
      talkingPoints: [
        { id: "hook_1", text: "Teamwork", why: "Discuss collaboration" },
      ],
    },
    facts: [
      { id: "education_1", path: ["education", 0] },
      {
        id: "research_publications_count",
        path: ["research", "publicationsCount"],
      },
      { id: "interest_0", path: ["interests", 0] },
      { id: "hook_1", path: ["talkingPoints", 0] },
    ],
    processingOutcome: "COMPLETE",
    interviewReady: true,
    notices: [],
    removedFactIds: [],
    extraction: { cv: { format: "pdf", outcome: "text", pageCount: 1 } },
  };
}
function reply(value: unknown, status = 200) {
  return new Response(JSON.stringify(value), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}
async function safeError(operation: Promise<unknown>, code: string) {
  const error: unknown = await operation.catch((error: unknown) => error);
  expect(error).toBeInstanceOf(SetupError);
  expect(error).toMatchObject({ code });
  expect(String(error)).not.toContain(privateCanary);
  expect(JSON.stringify(error)).not.toContain(privateCanary);
  expect((error as Error).cause).toBeUndefined();
}

describe("setup API contracts", () => {
  it("rejects non-string or duplicate removal IDs before sending", async () => {
    const fetcher = vi.fn<typeof fetch>();
    const client = createSetupClient(fetcher);
    await safeError(
      client.remove(setupId, [1] as unknown as string[]),
      "invalid_request",
    );
    await safeError(
      client.remove(setupId, ["interest_0", "interest_0"]),
      "invalid_request",
    );
    await safeError(client.review("bad"), "invalid_request");
    expect(fetcher).not.toHaveBeenCalled();
  });
  it("uses fixed same-origin POST routes and keeps identifiers out of URLs", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValueOnce(reply(review()))
      .mockResolvedValueOnce(reply(review()))
      .mockResolvedValueOnce(reply(review()))
      .mockResolvedValueOnce(new Response(null, { status: 204 }));
    const client = createSetupClient(fetcher);
    const signal = new AbortController().signal;
    await client.parse(configuration, {}, signal);
    await client.review(setupId, signal);
    await client.remove(setupId, ["interest_0"], signal);
    await client.discard(setupId, signal);
    expect(fetcher.mock.calls.map(([path]) => path)).toEqual([
      "/api/cv/parse",
      "/api/cv/review",
      "/api/cv/remove",
      "/api/cv/discard",
    ]);
    for (const [, init] of fetcher.mock.calls)
      expect(init).toMatchObject({
        method: "POST",
        credentials: "same-origin",
        redirect: "error",
        cache: "no-store",
        signal,
      });
    expect(JSON.parse(fetcher.mock.calls[0][1]?.body as string)).toEqual({
      configuration,
    });
    expect(JSON.parse(fetcher.mock.calls[2][1]?.body as string)).toEqual({
      setupId,
      factIds: ["interest_0"],
    });
  });

  it("sends statement-only JSON and does not require a CV", async () => {
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(reply(review()));
    await createSetupClient(fetcher).parse(configuration, {
      personalStatementText: privateCanary,
    });
    expect(JSON.parse(fetcher.mock.calls[0][1]?.body as string)).toEqual({
      configuration,
      personalStatementText: privateCanary,
    });
  });

  it.each([false, true])(
    "uses browser multipart boundaries for CV plus statement file=%s",
    async (statementFile) => {
      const fetcher = vi.fn<typeof fetch>().mockResolvedValue(reply(review()));
      const cv = new File(["synthetic pdf"], "example.pdf", {
        type: "application/pdf",
      });
      const statement = new File(["synthetic docx"], "statement.docx");
      await createSetupClient(fetcher).parse(configuration, {
        cv,
        ...(statementFile
          ? { personalStatement: statement }
          : { personalStatementText: "Synthetic statement" }),
      });
      const init = fetcher.mock.calls[0][1];
      expect(init?.headers).not.toHaveProperty("Content-Type");
      expect(init?.body).toBeInstanceOf(FormData);
      const form = init?.body as FormData;
      expect(JSON.parse(form.get("configuration") as string)).toEqual(
        configuration,
      );
      expect(form.get("cv")).toBe(cv);
      expect(
        form.get(statementFile ? "personalStatement" : "personalStatementText"),
      ).toEqual(statementFile ? statement : "Synthetic statement");
    },
  );

  it("freezes the complete review projection", () => {
    const result = parseReviewResponse(review());
    expect(Object.isFrozen(result)).toBe(true);
    expect(Object.isFrozen(result.facts[0].path)).toBe(true);
    expect(Object.isFrozen(result.cvProfile?.education[0])).toBe(true);
    expect(Object.isFrozen(result.cvProfile?.research.topics)).toBe(true);
    expect(Object.isFrozen(result.extraction.cv)).toBe(true);
  });

  it("accepts the explicit no-profile result and fully removed collections", () => {
    expect(
      parseReviewResponse({
        setupId,
        cvProfile: null,
        processingOutcome: null,
        interviewReady: true,
        notices: [],
        facts: [],
        removedFactIds: [],
        extraction: {},
      }).cvProfile,
    ).toBeNull();
    const result = review();
    result.cvProfile.talkingPoints = [];
    result.facts = result.facts.filter((fact) => fact.id !== "hook_1");
    expect(parseReviewResponse(result).cvProfile?.talkingPoints).toEqual([]);
  });

  it.each([
    [{ cv: new File(["x"], "example.txt") }, "unsupported_format"],
    [{ cv: new File([], "example.pdf") }, "empty_file"],
    [
      { cv: new File([new Uint8Array(5 * 1024 * 1024 + 1)], "example.pdf") },
      "file_too_large",
    ],
    [{ personalStatementText: " " }, "empty_file"],
    [{ personalStatementText: "x".repeat(512 * 1024 + 1) }, "file_too_large"],
    [
      {
        personalStatement: new File(["x"], "example.pdf"),
        personalStatementText: "text",
      },
      "invalid_request",
    ],
  ])("rejects invalid uploads before sending (%#)", async (documents, code) => {
    const fetcher = vi.fn<typeof fetch>();
    await safeError(
      createSetupClient(fetcher).parse(configuration, documents),
      code,
    );
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([
    { ...configuration, specialty: "general-surgery" },
    { ...configuration, styles: [] },
    { ...configuration, styles: ["traditional", "traditional"] },
    { ...configuration, programNotes: "x".repeat(16001) },
    { ...configuration, programName: "x".repeat(257) },
    { ...configuration, systemPrompt: privateCanary },
  ])("rejects unsupported configuration (%#)", async (config) => {
    const fetcher = vi.fn<typeof fetch>();
    await safeError(
      createSetupClient(fetcher).parse(config as SetupConfiguration, {}),
      "invalid_request",
    );
    expect(fetcher).not.toHaveBeenCalled();
  });

  it.each([
    (value: ReturnType<typeof review>) => ({ ...value, setupId: "bad" }),
    (value: ReturnType<typeof review>) => ({ ...value, prompt: privateCanary }),
    (value: ReturnType<typeof review>) => ({
      ...value,
      facts: value.facts.slice(1),
    }),
    (value: ReturnType<typeof review>) => ({
      ...value,
      facts: [...value.facts, value.facts[0]],
    }),
    (value: ReturnType<typeof review>) => ({
      ...value,
      processingOutcome: "COMPLETE",
      interviewReady: true,
      notices: [],
      removedFactIds: ["education_1"],
    }),
    (value: ReturnType<typeof review>) => ({
      ...value,
      facts: value.facts.map((fact) => ({ ...fact, path: ["__proto__"] })),
    }),
    (value: ReturnType<typeof review>) => ({
      ...value,
      cvProfile: { ...value.cvProfile, interests: [42] },
    }),
    (value: ReturnType<typeof review>) => ({
      ...value,
      cvProfile: {
        ...value.cvProfile,
        research: { ...value.cvProfile.research, publicationsCount: -1 },
      },
    }),
    (value: ReturnType<typeof review>) => ({
      ...value,
      extraction: { cv: { format: "docx", outcome: "text", pageCount: 1 } },
    }),
  ])("rejects malformed fields and references (%#)", async (mutate) => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValue(reply(mutate(review())));
    await safeError(
      createSetupClient(fetcher).review(setupId),
      "invalid_response",
    );
  });

  it.each([
    [401, "unauthorized"],
    [403, "forbidden"],
    [404, "not_found"],
    [413, "file_too_large"],
    [415, "unsupported_format"],
    [503, "unavailable"],
  ])(
    "sanitizes status %s without reflecting error bodies",
    async (status, code) => {
      const fetcher = vi
        .fn<typeof fetch>()
        .mockResolvedValue(
          reply({ code: "unknown", message: privateCanary }, status),
        );
      await safeError(createSetupClient(fetcher).review(setupId), code);
    },
  );

  it("shows an approved processing code without reflecting the provider's message", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockResolvedValue(
        reply({ code: "insufficient_text", message: privateCanary }, 422),
      );
    await safeError(
      createSetupClient(fetcher).parse(configuration, {}),
      "insufficient_text",
    );
  });

  it.each([
    '{"setupId":1,"setupId":2}',
    "{" + privateCanary,
    "x".repeat(1024 * 1024 + 1),
  ])(
    "rejects duplicate keys, malformed and oversized JSON (%#)",
    async (raw) => {
      const fetcher = vi
        .fn<typeof fetch>()
        .mockResolvedValue(new Response(raw));
      await safeError(
        createSetupClient(fetcher).review(setupId),
        "invalid_response",
      );
    },
  );

  it("sanitizes network exceptions and cancellation", async () => {
    const fetcher = vi
      .fn<typeof fetch>()
      .mockRejectedValue(new Error(privateCanary));
    await safeError(createSetupClient(fetcher).review(setupId), "network");
    const controller = new AbortController();
    controller.abort(privateCanary);
    await safeError(
      createSetupClient(fetcher).review(setupId, controller.signal),
      "cancelled",
    );
    expect(fetcher).toHaveBeenCalledTimes(1);
  });

  it.each(["planner_disabled", "planner_timeout", "planner_failed"] as const)(
    "preserves the safe %s classification without provider details",
    async (code) => {
      const fetcher = vi
        .fn<typeof fetch>()
        .mockResolvedValue(reply({ code, message: privateCanary }, 503));
      await safeError(
        createSetupClient(fetcher).parse(configuration, {}),
        code,
      );
    },
  );

  it("cancels an incomplete response stream without retaining its content", async () => {
    const cancel = vi.fn();
    const body = new ReadableStream<Uint8Array>({
      start(controller) {
        controller.enqueue(new TextEncoder().encode('{"setupId":"'));
      },
      cancel,
    });
    const fetcher = vi.fn<typeof fetch>().mockResolvedValue(new Response(body));
    const controller = new AbortController();
    const request = createSetupClient(fetcher).review(
      setupId,
      controller.signal,
    );
    await Promise.resolve();
    await Promise.resolve();
    controller.abort(privateCanary);
    await safeError(request, "cancelled");
    expect(cancel).toHaveBeenCalledOnce();
  });
});

it("accepts partial review but rejects contradictory readiness and private notices", () => {
  const value = {
    ...review(),
    processingOutcome: "PARTIAL",
    interviewReady: false,
    notices: ["questions_missing"],
  };
  expect(parseReviewResponse(value).interviewReady).toBe(false);
  expect(() =>
    parseReviewResponse({ ...value, interviewReady: true }),
  ).toThrow();
  expect(() =>
    parseReviewResponse({ ...value, notices: [privateCanary] }),
  ).toThrow();
  expect(() =>
    parseReviewResponse({ ...value, processingOutcome: "INVALID" }),
  ).toThrow();
});
