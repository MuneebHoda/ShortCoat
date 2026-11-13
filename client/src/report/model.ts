import type { CameraTotals } from "../camera/metrics";
import { cameraSummary } from "../camera/summary";
import type { PublicConfig } from "../config/client";
import {
  parseReportEnvelope,
  type DomainId,
  type ItemResult,
  type EvidenceQuote,
  type ReportEnvelope,
} from "../interview/report";

export type ReportOptions = Readonly<{
  specialty: string;
  features: Pick<
    PublicConfig["features"],
    | "showDomainScores"
    | "showWeightedAverage"
    | "showGlobalRating"
    | "eyeTrackingEnabled"
  >;
  /** The browser's own camera totals (#42); never part of the envelope or a score. */
  camera?: CameraTotals | null;
}>;
export const defaultReportOptions: ReportOptions = {
  specialty: "Internal Medicine",
  features: {
    showDomainScores: false,
    showWeightedAverage: false,
    showGlobalRating: false,
    eyeTrackingEnabled: false,
  },
};
export const disclaimer =
  "This is AI-generated practice feedback, not a faculty evaluation and not a prediction of match results. Accent and protected personal traits are not scored.";
export const domains: Record<DomainId, string> = {
  COMM: "Communication",
  PROF: "Professionalism",
  TEAM: "Teamwork",
  SELF: "Self-awareness",
  REAS: "Clinical reasoning",
  LEAD: "Leadership",
  FIT: "Fit",
  APP: "Application depth",
};
export type ReportSection = Readonly<{
  title: string;
  paragraphs: readonly string[];
  bullets?: readonly string[];
  quotes?: readonly EvidenceQuote[];
  sampleAnswer?: string | null;
}>;
export type ReportDocument = Readonly<{
  title: string;
  status: string;
  filename: string;
  sections: readonly ReportSection[];
  transcript: ReportEnvelope["transcript"];
}>;

const statusText = {
  complete: "Your practice report",
  partial:
    "Partial interview. Feedback covers the completed answers that were available.",
  insufficient_evidence:
    "Insufficient evidence. There were no completed answers to assess.",
  validation_failed:
    "Report validation failed. Only independently validated question feedback is shown; no completed assessment is claimed.",
  unavailable:
    "Report unavailable. The interview state is no longer available and cannot be recovered.",
};
const scored = (score: number | "NOT_ASSESSED" | null) =>
  score === null || score === "NOT_ASSESSED" ? "Not assessed" : `${score} / 5`;
const starLabels = {
  situationTask: "Situation and task",
  action: "Action",
  result: "Result",
  reflection: "Reflection",
  iStatements: "Your own contribution",
  oneExample: "One example",
};

/** One public, flag-filtered projection shared by HTML and PDF. No rubric lookup. */
export function buildReportDocument(
  raw: unknown,
  options: ReportOptions,
  date = new Date(),
): ReportDocument {
  const envelope = parseReportEnvelope(raw);
  const sections: ReportSection[] = [];
  const { report } = envelope;
  if (report) {
    const { feedback, scoreSheet } = report;
    sections.push({
      title: "Your strongest areas",
      paragraphs: feedback.summary.strongest.length
        ? []
        : ["There is not enough evidence to identify a strongest area."],
      bullets: feedback.summary.strongest.map(
        (entry) => `${domains[entry.domain]}: ${entry.why}`,
      ),
      quotes: feedback.summary.strongest.map((entry) => entry.quote),
    });
    sections.push({
      title: "Focus for next time",
      paragraphs: feedback.summary.weakest.length
        ? []
        : ["There is not enough evidence to identify a weakest area."],
      bullets: feedback.summary.weakest.map(
        (entry) => `${domains[entry.domain]}: ${entry.fix}`,
      ),
    });
    if (feedback.summary.modelAnswer)
      sections.push({
        title: "A stronger model answer",
        paragraphs: [feedback.summary.modelAnswer.answer],
      });
    for (const domain of scoreSheet.domains)
      sections.push({
        title: domains[domain.id],
        paragraphs: [
          domain.score === "NOT_ASSESSED"
            ? "Not assessed"
            : options.features.showDomainScores
              ? scored(domain.score)
              : "Assessed from your answers.",
        ],
        quotes: domain.quotes,
      });
    if (options.features.showWeightedAverage)
      sections.push({
        title: "Weighted average",
        paragraphs: [scored(scoreSheet.weightedAverage ?? null)],
      });
    if (options.features.showGlobalRating)
      sections.push({
        // Owner decision (#115): the label is fixed and never a prediction.
        title: "How a faculty rater might rank this interview",
        paragraphs: scoreSheet.global
          ? [
              "A practice estimate from this interview only. It is not a prediction of match results.",
              scored(scoreSheet.global.score),
              scoreSheet.global.label,
              ...(scoreSheet.global.justification
                ? [scoreSheet.global.justification]
                : []),
            ]
          : ["Not assessed"],
      });
  }
  const items = report?.feedback.items ?? envelope.items;
  for (const [index, item] of items.entries()) {
    const question = envelope.transcript
      .filter(
        (turn) => turn.speaker === "interviewer" && turn.itemId === item.itemId,
      )
      .map((turn) => turn.text)
      .join("\n");
    sections.push({
      title: `Question ${index + 1}`,
      paragraphs: [
        ...(question ? [question] : []),
        item.answerSummary,
        `Question score: ${scored(item.itemScore)}`,
      ],
    });
    itemSection(sections, "What worked", item.whatWorked);
    itemSection(sections, "What to change", item.whatToChange);
    sections.push({
      title: "A stronger answer",
      paragraphs: [],
      bullets: item.strongerAnswerOutline,
      sampleAnswer: item.sampleAnswer,
    });
    for (const evidence of item.domainEvidence)
      sections.push({
        title: `${domains[evidence.domain]} evidence`,
        paragraphs:
          evidence.score === "NOT_ASSESSED"
            ? ["Not assessed"]
            : options.features.showDomainScores
              ? [scored(evidence.score)]
              : [],
        quotes: evidence.quotes,
      });
    if (item.star)
      sections.push({
        title: "STAR check",
        paragraphs: [],
        bullets: Object.entries(item.star).map(
          ([key, value]) =>
            `${starLabels[key as keyof typeof starLabels]}: ${value === null ? "Not assessed" : value ? "Present" : "Needs practice"}`,
        ),
      });
    itemSection(
      sections,
      "From your CV or personal statement",
      item.cvOpportunities.map(
        (entry) =>
          `${entry.source === "cv" ? "CV" : "Personal statement"}: ${entry.howToUse}`,
      ),
    );
    addFlags(sections, item.flags);
  }
  if (!items.length)
    sections.push({
      title: "Question coaching",
      paragraphs: ["No validated question coaching is available."],
    });
  if (report) {
    const { feedback } = report;
    addFlags(sections, report.scoreSheet.flags);
    itemSection(sections, "Coaching for next time", feedback.flagsCoaching);
    if (feedback.applicantQuestions.length)
      sections.push({
        title: "Your questions for the program",
        paragraphs: [],
        bullets: feedback.applicantQuestions.map(
          (entry) =>
            `${entry.question} — ${entry.strength}. ${entry.why}${entry.betterAlternative ? ` Try: ${entry.betterAlternative}` : ""}`,
        ),
      });
    // Camera numerical aggregates have no approved report-envelope field. Do not
    // mistake model comments for measurements or invent a second camera wire shape.
    if (options.features.eyeTrackingEnabled && feedback.cameraPresence?.length)
      sections.push({
        title: "Camera presence cues",
        paragraphs: [
          "Optional coaching cues; these are not emotion or personality judgments.",
        ],
        bullets: feedback.cameraPresence.map(
          (entry) =>
            `${entry.metric.replaceAll("_", " ")}: ${entry.observation} ${entry.tip}`,
        ),
      });
    sections.push({
      title: "Practice next",
      paragraphs: [],
      bullets: feedback.practiceNext,
    });
    if (feedback.transcriptionCaveat)
      sections.push({
        title: "About the transcript",
        paragraphs: [feedback.transcriptionCaveat],
      });
  }
  if (
    options.features.eyeTrackingEnabled &&
    options.camera &&
    envelope.status !== "unavailable"
  ) {
    const summary = cameraSummary(options.camera);
    if (summary) sections.push({ title: "Camera presence", ...summary });
  }
  addDelivery(sections, envelope);
  sections.push({ title: "About this feedback", paragraphs: [disclaimer] });
  const day = `${date.getFullYear()}-${String(date.getMonth() + 1).padStart(2, "0")}-${String(date.getDate()).padStart(2, "0")}`;
  // Specialty is setup metadata, never derived from transcript or generated text.
  const specialty =
    options.specialty
      .replace(/[^A-Za-z0-9 -]/g, "")
      .trim()
      .replace(/\s+/g, "-")
      .slice(0, 80) || "Interview";
  return {
    title: "Practice reflection",
    status: statusText[envelope.status],
    filename: `Matchwise-Report-${specialty}-${day}.pdf`,
    sections,
    transcript: envelope.transcript,
  };
}

function itemSection(
  sections: ReportSection[],
  title: string,
  bullets: readonly string[],
) {
  if (bullets.length) sections.push({ title, paragraphs: [], bullets });
}
function addFlags(sections: ReportSection[], flags: ItemResult["flags"]) {
  if (flags.length)
    sections.push({
      title: "An opportunity to reframe",
      paragraphs: [],
      quotes: flags.map((flag) => flag.quote),
      bullets: flags.map((flag) => flag.coaching),
    });
}
function addDelivery(sections: ReportSection[], envelope: ReportEnvelope) {
  // #39 has already strictly checked #25's full discriminated metric shapes.
  const delivery = envelope.delivery;
  if (!delivery) return;
  const summary = delivery.summary as Record<string, unknown>;
  const pace = summary.pace as { status: string; wordsPerMinute?: number };
  const pauses = summary.longPauses as {
    status: string;
    count?: number;
    longestSeconds?: number | null;
  };
  const bullets: string[] = [];
  if (pace.status === "measured")
    bullets.push(
      `Speaking pace: ${pace.wordsPerMinute!.toFixed(1)} words per minute.`,
    );
  if (pauses.status === "measured")
    bullets.push(
      `Long pauses: ${pauses.count}.${pauses.longestSeconds !== null ? ` Longest: ${pauses.longestSeconds!.toFixed(1)} seconds.` : ""}`,
    );
  const answers = delivery.answers as {
    answerId: number;
    inputMode: string;
    answerLength: { status: string; seconds?: number };
  }[];
  for (const answer of answers)
    if (answer.answerLength.status === "measured")
      bullets.push(
        `Answer ${answer.answerId + 1} length: ${answer.answerLength.seconds!.toFixed(1)} seconds.`,
      );
  if (!bullets.length) return;
  const measured = new Set<string>();
  if (pace.status === "measured") measured.add("pace");
  if (pauses.status === "measured") measured.add("pauses");
  if (answers.some((answer) => answer.answerLength.status === "measured"))
    measured.add("length");
  sections.push({
    title: "Measured delivery",
    paragraphs: [
      "Timing measures are context for practice. Accent is never scored. Filler frequency is unavailable with the current transcription contract. Typed and mixed answers are excluded from speech measures.",
    ],
    bullets,
  });
  itemSection(
    sections,
    "Delivery coaching",
    (envelope.report?.feedback.delivery ?? [])
      .filter((entry) => measured.has(entry.metric))
      .map((entry) => `${entry.observation} ${entry.tip}`),
  );
}
