import type { CameraTotals } from "./metrics";

/** Provisional tip thresholds (owner decision 2026-11-12, tuned in #49). */
export const PROVISIONAL_TIP_THRESHOLDS = Object.freeze({
  steadyDegrees: 8,
  lookAwaysPerMinute: 1,
  framedShare: 0.8,
  sizeShare: 0.2,
  litShare: 0.8,
  faceShare: 0.8,
});

const percent = (share: number) => `${Math.round(share * 100)}%`;

/**
 * Presence measures and fixed tips from the browser's own totals. These are
 * presence cues only: no emotion or personality wording, and no score.
 */
export function cameraSummary(totals: CameraTotals): {
  paragraphs: string[];
  bullets: string[];
} | null {
  const overall = totals.overall;
  if (overall.samples === 0 || overall.eyeContactShare === null) return null;
  const t = PROVISIONAL_TIP_THRESHOLDS;
  const bullets = [
    `Eye contact: about ${percent(overall.eyeContactShare)} of the interview.`,
  ];
  if (totals.greetingSmileShare !== null)
    bullets.push(
      `Smile at the greeting: about ${percent(totals.greetingSmileShare)} of the greeting.`,
    );
  if (totals.closingSmileShare !== null)
    bullets.push(
      `Smile at the closing: about ${percent(totals.closingSmileShare)} of the closing.`,
    );
  const minutes = Math.max(overall.sampledSeconds / 60, 1);
  const away = `${overall.lookAways} look-away${overall.lookAways === 1 ? "" : "s"} longer than 2 seconds`;
  const unsteady =
    (overall.yawSdDegrees ?? 0) > t.steadyDegrees ||
    (overall.pitchSdDegrees ?? 0) > t.steadyDegrees ||
    overall.lookAways / minutes > t.lookAwaysPerMinute;
  bullets.push(
    unsteady
      ? `Steadiness: your head moved or turned away often (${away}). Try to keep your head steady and bring your gaze back to Dr. Morgan.`
      : `Steadiness: your head position stayed steady (${away}).`,
  );
  const framing: string[] = [];
  if ((overall.faceFoundShare ?? 0) < t.faceShare)
    framing.push("Framing: keep your face in view of the camera.");
  if (overall.centeredShare !== null && overall.centeredShare < t.framedShare)
    framing.push("Framing: center your face in the camera view.");
  if ((overall.faceTooSmallShare ?? 0) > t.sizeShare)
    framing.push("Framing: sit a little closer to the camera.");
  if ((overall.faceTooLargeShare ?? 0) > t.sizeShare)
    framing.push("Framing: sit a little farther from the camera.");
  if (overall.lightingOkShare !== null && overall.lightingOkShare < t.litShare)
    framing.push(
      "Lighting: add light in front of you, such as a lamp or a window you face.",
    );
  bullets.push(
    ...(framing.length
      ? framing
      : ["Framing and lighting: your face was well framed and lit."]),
  );
  return {
    paragraphs: [
      "Measured in your browser while camera feedback was on. These are presence cues only. They are not emotion or personality judgments and are not part of any score.",
    ],
    bullets,
  };
}
