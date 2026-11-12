// Must stay first: installs the privacy tripwires before the App evaluates.
import {
  captures,
  publications,
  recordingRoom,
  tracks,
  violations,
} from "./e2e-boundary";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";

import App from "../../src/App";
import { createConfigClient } from "../../src/config/client";
import { createSetupClient } from "../../src/setup/api";
import { createStartClient } from "../../src/interview/api";
import { createInterviewController } from "../../src/interview/controller";
import type { EnvelopeStatus } from "../../src/interview/report";
import { createReportEvents } from "../../src/report/events";
import { createMicrophoneController } from "../../src/media";
import type { StartRequest } from "../../src/interview/protocol";
import { syntheticReport } from "../fixtures/report";
import { ScriptedRoom, type RoomRecord } from "./e2e-room";
import "../../src/style.css";

/*
 * Test-only entry for issue #47. It mounts the production App through the
 * existing development composition point (`developmentJourney`, the same one
 * the setup demo uses) and keeps every client component real: config, pilot,
 * setup, start and report-event HTTP clients, setup/interview/report
 * controllers, the microphone controller with native Chromium capture, and the
 * report/PDF worker. Only two things are synthetic: the HTTP API (served by
 * the Playwright test) and the LiveKit room with the agent behind it
 * (ScriptedRoom). Production builds never include this file;
 * check-production-build rejects its marker.
 */
const marker = "SHORTCOAT_E2E_JOURNEY_FIXTURE";
const rooms: ScriptedRoom[] = [];

function interviewFactory(request: StartRequest) {
  return createInterviewController({
    startClient: createStartClient(request),
    transportFactory: () => {
      const room = new ScriptedRoom(
        createMicrophoneController(recordingRoom()),
      );
      rooms.push(room);
      return room;
    },
    // Production's default sink; development builds otherwise omit it.
    reportEvents: createReportEvents(),
  });
}

function current(): ScriptedRoom {
  const room = rooms.at(-1);
  if (!room) throw new Error("No synthetic room has been created.");
  return room;
}

const harness = {
  marker,
  room: current,
  /** Publishes a schema-valid synthetic report bound to an interview. */
  deliver(
    status: EnvelopeStatus = "complete",
    deliveryId: string = crypto.randomUUID(),
    interviewId?: string,
  ) {
    const room = current();
    const bound = interviewId ?? room.record.interviewId ?? "";
    const base = syntheticReport();
    const envelope = syntheticReport({
      interviewId: bound,
      deliveryId,
      status,
      report:
        status === "complete" || status === "partial" ? base.report : null,
      items: status === "validation_failed" ? base.report!.feedback.items : [],
      delivery: status === "unavailable" ? null : base.delivery,
      transcript: status === "unavailable" ? [] : base.transcript,
    });
    room.report(envelope, deliveryId, bound);
    return deliveryId;
  },
  /** An envelope with an extra private field, which must be rejected. */
  deliverInvalid(deliveryId: string = crypto.randomUUID()) {
    const room = current();
    const envelope = {
      ...syntheticReport({
        interviewId: room.record.interviewId ?? "",
        deliveryId,
      }),
      hiddenRubric: "SYNTHETIC_PRIVATE_RUBRIC",
    };
    room.report(envelope, deliveryId);
    return deliveryId;
  },
  /** The real start client must refuse a request the setup UI cannot build. */
  forgeStart(specialty: string): "rejected-before-network" | "constructed" {
    try {
      createStartClient({
        schemaVersion: 1,
        specialty,
        targetMinutes: 15,
        styles: ["traditional"],
        applicantType: "us_md",
        programType: "university",
        setupId: null,
      } as unknown as StartRequest);
      return "constructed";
    } catch {
      return "rejected-before-network";
    }
  },
  state() {
    return {
      violations: [...violations],
      captures: [...captures],
      publications: [...publications],
      liveTracks: tracks.filter((track) => track.readyState === "live").length,
      rooms: rooms.map((room): RoomRecord => structuredClone(room.record)),
    };
  },
};
declare global {
  interface Window {
    e2e: typeof harness;
  }
}
window.e2e = harness;

// Links in the development composition carry `?mock=1&demo=1`. Strip them so
// the real configuration client takes its HTTP path to the synthetic API.
history.replaceState(history.state, "", location.pathname);
const config = createConfigClient();
const root = document.getElementById("root");
if (!root) throw new Error("Synthetic journey root is unavailable.");
createRoot(root).render(
  <StrictMode>
    <BrowserRouter>
      <App
        configClient={{
          kind: "development-mock",
          load: (signal) => config.load(signal),
        }}
        developmentJourney={{
          client: createSetupClient(),
          interviewFactory,
        }}
      />
    </BrowserRouter>
  </StrictMode>,
);
