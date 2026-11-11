import { createStartClient, type InterviewStartClient } from "../interview/api";
import type { StartRequest } from "../interview/protocol";
import { submitSurvey, type Rating, type SurveyPayload } from "./api";

/** Link optional setup confidence only after the server supplies an owned interview ID. */
export function createConfidenceStartClient(
  request: StartRequest,
  confidence: Rating | null,
  onFailure: () => void,
  start: InterviewStartClient = createStartClient(request),
): InterviewStartClient {
  let attempt: SurveyPayload | null = null;
  let pending: Promise<void> | null = null;
  return {
    async start(signal) {
      const response = await start.start(signal);
      if (confidence !== null && !signal.aborted) {
        if (!attempt || attempt.interviewId !== response.interviewId) {
          attempt = Object.freeze({
            schemaVersion: 1,
            submissionId: crypto.randomUUID(),
            context: "pre_interview",
            interviewId: response.interviewId,
            confidenceBefore: confidence,
          });
        }
        if (!pending) {
          // Optional metadata must not delay room connection or block the interview.
          pending = submitSurvey(attempt, signal)
            .then(() => undefined)
            .catch(() => {
              if (!signal.aborted) onFailure();
            })
            .finally(() => {
              pending = null;
            });
        }
      }
      return response;
    },
  };
}
