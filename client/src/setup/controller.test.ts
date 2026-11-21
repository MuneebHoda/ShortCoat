import { afterEach, describe, expect, it, vi } from "vitest";

import {
  parseReviewResponse,
  SetupError,
  type ReviewResponse,
  type SetupClient,
  type SetupConfiguration,
} from "./api";
import { createSetupController, type SetupController } from "./controller";

const setupId = "11111111-1111-4111-8111-111111111111";
const secondId = "22222222-2222-4222-8222-222222222222";
const configuration: SetupConfiguration = {
  specialty: "internal-medicine",
  applicantType: "us_md",
  programType: "university",
  styles: ["traditional"],
  targetMinutes: 30,
  programName: "Synthetic Program",
  programNotes: "Synthetic context",
};
function review(id = setupId, removed: readonly string[] = []): ReviewResponse {
  const interests = ["Gardening", "Music"];
  const retained = interests.flatMap((text, index) =>
    removed.includes(`interest_${index}`)
      ? []
      : [{ text, id: `interest_${index}` }],
  );
  return parseReviewResponse({
    setupId: id,
    cvProfile: {
      education: [],
      experiences: [],
      research: {
        publicationsCount: null,
        presentationsCount: null,
        topics: [],
      },
      awards: [],
      skillsAndLanguages: [],
      interests: retained.map((item) => item.text),
      gapsOrTransitions: [],
      talkingPoints: [],
    },
    facts: retained.map((item, index) => ({
      id: item.id,
      path: ["interests", index],
    })),
    processingOutcome: "COMPLETE",
    interviewReady: true,
    notices: [],
    removedFactIds: removed,
    extraction: {},
  });
}
function client() {
  return {
    parse: vi.fn<SetupClient["parse"]>().mockResolvedValue(review()),
    review: vi.fn<SetupClient["review"]>().mockResolvedValue(review()),
    remove: vi
      .fn<SetupClient["remove"]>()
      .mockResolvedValue(review(setupId, ["interest_0"])),
    discard: vi.fn<SetupClient["discard"]>().mockResolvedValue(undefined),
  };
}
function deferred<T>() {
  let resolve!: (value: T) => void;
  let reject!: (error: unknown) => void;
  const promise = new Promise<T>((yes, no) => {
    resolve = yes;
    reject = no;
  });
  return { promise, resolve, reject };
}
const controllers: SetupController[] = [];
function create(fake = client()) {
  const controller = createSetupController(fake);
  controllers.push(controller);
  return { fake, controller };
}
afterEach(() => {
  for (const controller of controllers.splice(0)) controller.dispose();
  vi.useRealTimers();
  vi.restoreAllMocks();
});

describe("memory-owned setup state", () => {
  it("prepares a configured no-document setup and emits the existing content-free start contract", async () => {
    const { fake, controller } = create();
    fake.parse.mockResolvedValue(
      parseReviewResponse({
        setupId,
        cvProfile: null,
        processingOutcome: null,
        interviewReady: true,
        notices: [],
        facts: [],
        removedFactIds: [],
        extraction: {},
      }),
    );
    expect(controller.startRequest()).toBeNull();
    await controller.submit(configuration, {});
    expect(fake.parse).toHaveBeenCalledWith(
      configuration,
      {},
      expect.any(AbortSignal),
    );
    expect(controller.startRequest()).toEqual({
      schemaVersion: 1,
      specialty: "internal-medicine",
      applicantType: "us_md",
      programType: "university",
      styles: ["traditional"],
      targetMinutes: 30,
      setupId,
    });
    expect(controller.startRequest()).not.toHaveProperty("programNotes");
    expect(controller.snapshot().review?.cvProfile).toBeNull();
  });

  it("freezes its configuration and does not retain upload objects in snapshots", async () => {
    const { controller } = create();
    const styles: SetupConfiguration["styles"][number][] = ["traditional"];
    await controller.submit(
      { ...configuration, styles },
      { personalStatementText: "SYNTHETIC_PRIVATE_UPLOAD" },
    );
    styles.push("behavioral");
    expect(controller.snapshot().configuration?.styles).toEqual([
      "traditional",
    ]);
    expect(JSON.stringify(controller.snapshot())).not.toContain(
      "SYNTHETIC_PRIVATE_UPLOAD",
    );
    expect(Object.isFrozen(controller.snapshot())).toBe(true);
  });

  it("discards replaced setup IDs and ignores late upload results", async () => {
    const { fake, controller } = create();
    const pending = deferred<ReviewResponse>();
    fake.parse
      .mockReturnValueOnce(pending.promise)
      .mockResolvedValueOnce(review(secondId));
    const first = controller.submit(configuration, {});
    const signal = fake.parse.mock.calls[0][2];
    await controller.submit(
      { ...configuration, programName: "", programNotes: "" },
      {},
    );
    pending.resolve(review());
    await first;
    expect(signal?.aborted).toBe(true);
    expect(controller.startRequest()?.setupId).toBe(secondId);
    expect(fake.discard).toHaveBeenCalledWith(setupId, expect.any(AbortSignal));
    expect(controller.snapshot().configuration?.programNotes).toBe("");
  });

  it("clears existing review and rejects late completion after cancellation or logout disposal", async () => {
    for (const action of ["cancel", "abandon", "dispose"] as const) {
      const { fake, controller } = create();
      await controller.submit(configuration, {});
      const pending = deferred<ReviewResponse>();
      fake.parse.mockReturnValueOnce(pending.promise);
      const work = controller.submit(configuration, {});
      controller[action]();
      pending.resolve(review(secondId));
      await work;
      expect(controller.snapshot()).toMatchObject({
        phase: "idle",
        review: null,
        configuration: null,
      });
      expect(controller.startRequest()).toBeNull();
      expect(fake.discard).toHaveBeenCalledWith(
        setupId,
        expect.any(AbortSignal),
      );
      expect(fake.discard).toHaveBeenCalledWith(
        secondId,
        expect.any(AbortSignal),
      );
    }
  });

  it("bounds parsing even when a transport ignores AbortSignal and discards a later result", async () => {
    vi.useFakeTimers();
    const { fake, controller } = create();
    const pending = deferred<ReviewResponse>();
    fake.parse.mockReturnValueOnce(pending.promise);
    const work = controller.submit(configuration, {});
    await vi.advanceTimersByTimeAsync(59_999);
    expect(controller.snapshot().phase).toBe("processing");
    await vi.advanceTimersByTimeAsync(1);
    await work;
    expect(controller.snapshot()).toMatchObject({
      phase: "error",
      error: "network",
    });
    expect(fake.parse.mock.calls[0][2]?.aborted).toBe(true);
    expect(controller.startRequest()).toBeNull();
    pending.resolve(review());
    await Promise.resolve();
    expect(fake.discard).toHaveBeenCalledWith(setupId, expect.any(AbortSignal));
  });

  it("serializes removals and only enables start after every response is confirmed", async () => {
    const { fake, controller } = create();
    await controller.submit(configuration, {});
    const first = deferred<ReviewResponse>();
    fake.remove
      .mockReturnValueOnce(first.promise)
      .mockResolvedValueOnce(review(setupId, ["interest_0", "interest_1"]));
    const one = controller.remove(["interest_0"]);
    const two = controller.remove(["interest_1"]);
    expect(controller.startRequest()).toBeNull();
    await Promise.resolve();
    expect(fake.remove).toHaveBeenCalledTimes(1);
    first.resolve(review(setupId, ["interest_0"]));
    await Promise.all([one, two]);
    expect(fake.remove).toHaveBeenCalledTimes(2);
    expect(controller.snapshot().review?.cvProfile?.interests).toEqual([]);
    expect(controller.snapshot().review?.removedFactIds).toEqual([
      "interest_0",
      "interest_1",
    ]);
    expect(controller.startRequest()?.setupId).toBe(setupId);
  });

  it("does not restore removed facts on refresh/back-navigation", async () => {
    const { fake, controller } = create();
    await controller.submit(configuration, {});
    await controller.remove(["interest_0"]);
    fake.review.mockResolvedValueOnce(review());
    await controller.refresh();
    expect(controller.snapshot()).toMatchObject({
      phase: "error",
      error: "invalid_response",
    });
    expect(controller.snapshot().review?.cvProfile?.interests).toEqual([
      "Music",
    ]);
    expect(controller.startRequest()).toBeNull();
    fake.review.mockResolvedValueOnce(review(setupId, ["interest_0"]));
    await controller.refresh();
    expect(controller.startRequest()?.setupId).toBe(setupId);
  });

  it("keeps uncertain removals blocked until an authoritative refresh succeeds", async () => {
    const { fake, controller } = create();
    await controller.submit(configuration, {});
    fake.remove.mockRejectedValueOnce(
      new Error("SYNTHETIC_PRIVATE_PROVIDER_ERROR"),
    );
    await controller.remove(["interest_0"]);
    expect(controller.snapshot()).toMatchObject({
      phase: "error",
      error: "network",
    });
    expect(JSON.stringify(controller.snapshot())).not.toContain(
      "SYNTHETIC_PRIVATE_PROVIDER_ERROR",
    );
    expect(controller.startRequest()).toBeNull();
    fake.review.mockResolvedValueOnce(review(setupId, ["interest_0"]));
    await controller.refresh();
    expect(controller.startRequest()?.setupId).toBe(setupId);
    expect(controller.snapshot().review?.cvProfile?.interests).toEqual([
      "Music",
    ]);
  });

  it.each(["unauthorized", "expired", "not_found"] as const)(
    "clears private state on %s",
    async (code) => {
      const { fake, controller } = create();
      await controller.submit(configuration, {});
      fake.review.mockRejectedValueOnce(new SetupError(code));
      await controller.refresh();
      expect(controller.snapshot()).toMatchObject({
        phase: "error",
        review: null,
        configuration: null,
        error: code,
      });
      expect(controller.startRequest()).toBeNull();
    },
  );

  it("bounds review and removal requests without retrying", async () => {
    vi.useFakeTimers();
    const { fake, controller } = create();
    await controller.submit(configuration, {});
    fake.review.mockReturnValue(new Promise(() => undefined));
    const work = controller.refresh();
    await vi.advanceTimersByTimeAsync(15_000);
    await work;
    expect(controller.snapshot().phase).toBe("error");
    expect(fake.review).toHaveBeenCalledTimes(1);
    expect(controller.startRequest()).toBeNull();
  });

  it("never retries or retains content from invalid configuration", async () => {
    const { fake, controller } = create();
    await controller.submit(
      {
        ...configuration,
        specialty: "general-surgery",
      } as unknown as SetupConfiguration,
      {},
    );
    expect(controller.snapshot()).toMatchObject({
      phase: "error",
      review: null,
      configuration: null,
      error: "invalid_request",
    });
    expect(fake.parse).not.toHaveBeenCalled();
  });
});

it("retains partial facts for review and blocks start, including after removal", async () => {
  const { fake, controller } = create();
  const partial = Object.freeze({
    ...review(),
    processingOutcome: "PARTIAL" as const,
    interviewReady: false,
    notices: ["questions_missing"],
  });
  fake.parse.mockResolvedValue(partial);
  await controller.submit(configuration, {
    personalStatementText: "Synthetic source",
  });
  expect(controller.snapshot().phase).toBe("ready");
  expect(controller.snapshot().review?.facts.length).toBe(2);
  expect(controller.startRequest()).toBeNull();
  fake.parse.mockResolvedValue(review());
  fake.remove.mockResolvedValue(
    Object.freeze({
      ...review(setupId, ["interest_0"]),
      processingOutcome: "PARTIAL",
      interviewReady: false,
      notices: ["questions_missing"],
    }),
  );
  await controller.submit(configuration, {});
  expect(controller.startRequest()).not.toBeNull();
  await controller.remove(["interest_0"]);
  expect(controller.startRequest()).toBeNull();
});
