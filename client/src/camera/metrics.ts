/**
 * Camera presence totals (#42). Only these numbers ever leave the browser, and only
 * as the reply to the agent's `mw.getCameraMetrics` RPC. No frame, image, landmark,
 * blendshape or per-sample history is retained: each sample updates running totals
 * and is then dropped.
 *
 * Thresholds are PROVISIONAL (owner decision 2026-11-12); they are tuned during
 * pilot QA (#49). Results are presence cues, never emotion, personality or score.
 */

export const CAMERA_METRICS_METHOD = "mw.getCameraMetrics";
export const CAMERA_METRICS_MAX_BYTES = 15_000;
export const MAX_ANSWERS = 64;

export const PROVISIONAL_THRESHOLDS = Object.freeze({
  yawDegrees: 15,
  pitchDegrees: 12,
  gazeOffset: 0.35,
  lookAwaySeconds: 2,
  smile: 0.5,
  centerLow: 0.3,
  centerHigh: 0.7,
  faceHeightLow: 0.25,
  faceHeightHigh: 0.6,
  brightnessLow: 0.25,
  brightnessHigh: 0.85,
  minimumFps: 3,
});

/** One analyzed frame, as numbers. Discarded after it updates the totals. */
export type FrameSample = Readonly<{
  found: boolean;
  yaw: number;
  pitch: number;
  gazeH: number;
  gazeV: number;
  smile: number;
  centerX: number;
  centerY: number;
  height: number;
  brightness: number;
}>;

export type Baseline = Readonly<{
  yaw: number;
  pitch: number;
  gazeH: number;
  gazeV: number;
}>;

export type PresenceAggregate = Readonly<{
  sampledSeconds: number;
  samples: number;
  faceFoundShare: number | null;
  eyeContactShare: number | null;
  yawSdDegrees: number | null;
  pitchSdDegrees: number | null;
  lookAways: number;
  centeredShare: number | null;
  faceSizeOkShare: number | null;
  faceTooSmallShare: number | null;
  faceTooLargeShare: number | null;
  lightingOkShare: number | null;
}>;

export type AnswerPresence = PresenceAggregate &
  Readonly<{ segmentId: string }>;

export type CameraMetrics = Readonly<{
  schemaVersion: 1;
  interviewId: string;
  overall: PresenceAggregate;
  greetingSmileShare: number | null;
  closingSmileShare: number | null;
  answers: readonly AnswerPresence[];
}>;

/** What the report shows the student; the same numbers the agent may receive. */
export type CameraTotals = Omit<CameraMetrics, "schemaVersion" | "interviewId">;

const SEGMENT = /^mw-[1-9][0-9]{0,5}$/;

export function eyeContact(sample: FrameSample, baseline: Baseline): boolean {
  const t = PROVISIONAL_THRESHOLDS;
  return (
    sample.found &&
    Math.abs(sample.yaw - baseline.yaw) <= t.yawDegrees &&
    Math.abs(sample.pitch - baseline.pitch) <= t.pitchDegrees &&
    Math.abs(sample.gazeH - baseline.gazeH) <= t.gazeOffset &&
    Math.abs(sample.gazeV - baseline.gazeV) <= t.gazeOffset
  );
}

class Spread {
  #count = 0;
  #mean = 0;
  #squares = 0;

  add(value: number): void {
    this.#count += 1;
    const delta = value - this.#mean;
    this.#mean += delta / this.#count;
    this.#squares += delta * (value - this.#mean);
  }

  deviation(): number {
    return this.#count > 1 ? Math.sqrt(this.#squares / this.#count) : 0;
  }
}

const share = (part: number, whole: number) =>
  Math.round((part / whole) * 10_000) / 10_000;

/** Running totals for one window (the whole interview, or one answer). */
export class WindowTotals {
  #samples = 0;
  #found = 0;
  #seconds = 0;
  #eye = 0;
  #centered = 0;
  #sizeOk = 0;
  #small = 0;
  #large = 0;
  #lit = 0;
  #yaw = new Spread();
  #pitch = new Spread();
  #lookAways = 0;
  #awaySeconds = 0;
  #awayCounted = false;

  get samples(): number {
    return this.#samples;
  }

  add(sample: FrameSample, seconds: number, baseline: Baseline): void {
    const t = PROVISIONAL_THRESHOLDS;
    this.#samples += 1;
    this.#seconds += seconds;
    if (
      sample.brightness >= t.brightnessLow &&
      sample.brightness <= t.brightnessHigh
    )
      this.#lit += 1;
    if (eyeContact(sample, baseline)) {
      this.#eye += 1;
      this.#awaySeconds = 0;
      this.#awayCounted = false;
    } else {
      this.#awaySeconds += seconds;
      if (!this.#awayCounted && this.#awaySeconds > t.lookAwaySeconds) {
        this.#lookAways += 1;
        this.#awayCounted = true;
      }
    }
    if (!sample.found) return;
    this.#found += 1;
    this.#yaw.add(sample.yaw - baseline.yaw);
    this.#pitch.add(sample.pitch - baseline.pitch);
    if (
      sample.centerX >= t.centerLow &&
      sample.centerX <= t.centerHigh &&
      sample.centerY >= t.centerLow &&
      sample.centerY <= t.centerHigh
    )
      this.#centered += 1;
    if (sample.height < t.faceHeightLow) this.#small += 1;
    else if (sample.height > t.faceHeightHigh) this.#large += 1;
    else this.#sizeOk += 1;
  }

  aggregate(): PresenceAggregate {
    const n = this.#samples;
    if (n === 0)
      return Object.freeze({
        sampledSeconds: 0,
        samples: 0,
        faceFoundShare: null,
        eyeContactShare: null,
        yawSdDegrees: null,
        pitchSdDegrees: null,
        lookAways: 0,
        centeredShare: null,
        faceSizeOkShare: null,
        faceTooSmallShare: null,
        faceTooLargeShare: null,
        lightingOkShare: null,
      });
    const f = this.#found;
    const face = (value: number) => (f > 0 ? share(value, f) : null);
    const degrees = (value: number) =>
      f > 0 ? Math.min(180, Math.round(value * 100) / 100) : null;
    return Object.freeze({
      sampledSeconds: Math.min(7200, Math.round(this.#seconds * 10) / 10),
      samples: Math.min(100_000, n),
      // A face seen at least once never rounds down to "never seen".
      faceFoundShare: f > 0 ? Math.max(share(f, n), 0.0001) : 0,
      eyeContactShare: share(this.#eye, n),
      yawSdDegrees: degrees(this.#yaw.deviation()),
      pitchSdDegrees: degrees(this.#pitch.deviation()),
      lookAways: Math.min(10_000, this.#lookAways),
      centeredShare: face(this.#centered),
      faceSizeOkShare: face(this.#sizeOk),
      faceTooSmallShare: face(this.#small),
      faceTooLargeShare: face(this.#large),
      lightingOkShare: share(this.#lit, n),
    });
  }
}

type Window = { totals: WindowTotals; segmentId: string | null };

/**
 * Whole-interview totals with greeting, answer and closing windows. Answer windows
 * follow the agent's `listening` activity and are labeled with the student's own
 * final caption segment ID; unlabeled windows count only toward the overall total.
 */
export class PresenceTotals {
  readonly #baseline: Baseline;
  #overall = new WindowTotals();
  #answers: Window[] = [];
  #open: Window | null = null;
  #answered = false;
  #closing = false;
  #greeting = { found: 0, smiling: 0 };
  #close = { found: 0, smiling: 0 };

  constructor(baseline: Baseline) {
    this.#baseline = baseline;
  }

  /** Validated agent status: activity and phase only. */
  observe(activity: string, phase: string): void {
    this.#closing = phase === "close";
    if (activity === "listening" && !this.#closing) {
      if (this.#open === null) {
        this.#open = { totals: new WindowTotals(), segmentId: null };
        this.#answered = true;
        this.#answers.push(this.#open);
        if (this.#answers.length > MAX_ANSWERS * 2) this.#answers.shift();
      }
    } else this.#open = null;
  }

  /** A validated student final caption from the bound agent. */
  caption(segmentId: string): void {
    if (!SEGMENT.test(segmentId)) return;
    if (this.#answers.some((window) => window.segmentId === segmentId)) return;
    // The caption for a finished turn arrives as that answer window closes, before
    // Dr. Morgan's next question opens another. A silent window (for example during
    // a nudge) keeps no label, and a second caption in one window is ignored.
    const latest = this.#answers.at(-1);
    if (latest && latest.segmentId === null) latest.segmentId = segmentId;
  }

  add(sample: FrameSample, seconds: number): void {
    this.#overall.add(sample, seconds, this.#baseline);
    this.#open?.totals.add(sample, seconds, this.#baseline);
    const smile = sample.smile >= PROVISIONAL_THRESHOLDS.smile;
    const target = this.#closing
      ? this.#close
      : this.#answered
        ? null
        : this.#greeting;
    if (target && sample.found) {
      target.found += 1;
      if (smile) target.smiling += 1;
    }
  }

  totals(): CameraTotals {
    const answers = this.#answers
      .filter((window) => window.segmentId !== null)
      .slice(0, MAX_ANSWERS)
      .map((window) =>
        Object.freeze({
          segmentId: window.segmentId as string,
          ...window.totals.aggregate(),
        }),
      );
    return Object.freeze({
      overall: this.#overall.aggregate(),
      greetingSmileShare:
        this.#greeting.found > 0
          ? share(this.#greeting.smiling, this.#greeting.found)
          : null,
      closingSmileShare:
        this.#close.found > 0
          ? share(this.#close.smiling, this.#close.found)
          : null,
      answers: Object.freeze(answers),
    });
  }
}

/** The RPC reply: totals within the RPC size bound, or `{}` when unavailable. */
export function serializeMetrics(
  interviewId: string,
  totals: CameraTotals | null,
): string {
  if (totals === null) return "{}";
  let answers = [...totals.answers];
  for (;;) {
    const text = JSON.stringify({
      schemaVersion: 1,
      interviewId,
      overall: totals.overall,
      greetingSmileShare: totals.greetingSmileShare,
      closingSmileShare: totals.closingSmileShare,
      answers,
    } satisfies CameraMetrics);
    if (new TextEncoder().encode(text).length <= CAMERA_METRICS_MAX_BYTES)
      return text;
    if (answers.length === 0) return "{}";
    answers = answers.slice(0, -1);
  }
}

const AGGREGATE_KEYS = [
  "sampledSeconds",
  "samples",
  "faceFoundShare",
  "eyeContactShare",
  "yawSdDegrees",
  "pitchSdDegrees",
  "lookAways",
  "centeredShare",
  "faceSizeOkShare",
  "faceTooSmallShare",
  "faceTooLargeShare",
  "lightingOkShare",
] as const;

function exactKeys(value: unknown, keys: readonly string[]): boolean {
  return (
    !!value &&
    typeof value === "object" &&
    !Array.isArray(value) &&
    Object.keys(value).length === keys.length &&
    keys.every((key) => Object.hasOwn(value, key))
  );
}

const ranged = (value: unknown, max: number) =>
  typeof value === "number" &&
  Number.isFinite(value) &&
  value >= 0 &&
  value <= max;
const nullableShare = (value: unknown) => value === null || ranged(value, 1);
const nullableDegrees = (value: unknown) =>
  value === null || ranged(value, 180);

function validAggregate(value: unknown): boolean {
  if (!exactKeys(value, AGGREGATE_KEYS)) return false;
  const a = value as Record<(typeof AGGREGATE_KEYS)[number], unknown>;
  if (
    !ranged(a.sampledSeconds, 7200) ||
    !Number.isInteger(a.samples) ||
    !ranged(a.samples, 100_000) ||
    !Number.isInteger(a.lookAways) ||
    !ranged(a.lookAways, 10_000) ||
    ![a.faceFoundShare, a.eyeContactShare, a.lightingOkShare].every(
      nullableShare,
    ) ||
    ![a.yawSdDegrees, a.pitchSdDegrees].every(nullableDegrees) ||
    ![
      a.centeredShare,
      a.faceSizeOkShare,
      a.faceTooSmallShare,
      a.faceTooLargeShare,
    ].every(nullableShare)
  )
    return false;
  const every = [a.faceFoundShare, a.eyeContactShare, a.lightingOkShare];
  const face = [
    a.yawSdDegrees,
    a.pitchSdDegrees,
    a.centeredShare,
    a.faceSizeOkShare,
    a.faceTooSmallShare,
    a.faceTooLargeShare,
  ];
  if (a.samples === 0)
    return (
      a.sampledSeconds === 0 &&
      a.lookAways === 0 &&
      [...every, ...face].every((item) => item === null)
    );
  if (every.some((item) => item === null)) return false;
  const found = (a.faceFoundShare as number) > 0;
  if (face.some((item) => (item === null) === found)) return false;
  return (
    !found ||
    (face.slice(3) as number[]).reduce((sum, item) => sum + item, 0) <= 1.000001
  );
}

/** Mirrors the Python contract; used to prove both sides accept the same shapes. */
export function validCameraMetrics(
  value: unknown,
  interviewId: string,
): value is CameraMetrics {
  if (
    !exactKeys(value, [
      "schemaVersion",
      "interviewId",
      "overall",
      "greetingSmileShare",
      "closingSmileShare",
      "answers",
    ])
  )
    return false;
  const m = value as Record<string, unknown>;
  if (
    m.schemaVersion !== 1 ||
    m.interviewId !== interviewId ||
    !validAggregate(m.overall) ||
    !nullableShare(m.greetingSmileShare) ||
    !nullableShare(m.closingSmileShare) ||
    !Array.isArray(m.answers) ||
    m.answers.length > MAX_ANSWERS
  )
    return false;
  const seen = new Set<string>();
  for (const answer of m.answers as unknown[]) {
    if (!answer || typeof answer !== "object") return false;
    const { segmentId, ...rest } = answer as Record<string, unknown>;
    if (
      typeof segmentId !== "string" ||
      !SEGMENT.test(segmentId) ||
      seen.has(segmentId) ||
      !validAggregate(rest)
    )
      return false;
    seen.add(segmentId);
  }
  return true;
}
