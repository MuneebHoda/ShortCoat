import {
  parseStartRequest,
  parseStartResponse,
  type StartRequest,
  type StartResponse,
} from "./protocol";

export interface InterviewStartClient {
  start(signal: AbortSignal): Promise<StartResponse>;
}

export class StartError extends Error {
  constructor(
    readonly code: "sign_in_required" | "unavailable" | "start_failed",
  ) {
    super(code);
  }
}

export function createStartClient(request: StartRequest): InterviewStartClient {
  const validated = parseStartRequest(request);
  return {
    async start(signal) {
      try {
        const response = await fetch("/api/interview/start", {
          method: "POST",
          credentials: "same-origin",
          redirect: "error",
          cache: "no-store",
          signal,
          headers: {
            "Content-Type": "application/json",
            Accept: "application/json",
          },
          body: JSON.stringify(validated),
        });
        if (response.status === 401) throw new StartError("sign_in_required");
        if (response.status === 503) throw new StartError("unavailable");
        if (!response.ok) throw new StartError("start_failed");
        return parseStartResponse(await response.text());
      } catch (error) {
        if (error instanceof StartError) throw error;
        throw new StartError("start_failed");
      }
    },
  };
}
