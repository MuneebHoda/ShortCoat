import { useState } from "react";
import { createRoot } from "react-dom/client";

import { PostReportSurvey } from "../../src/surveys";
import "../../src/style.css";

// Test-only completion event fixture. No report generation, route, data or persistence.
const marker = "SHORTCOAT_SURVEY_BROWSER_FIXTURE";
const reports = [
  "d909da34-7d21-4346-9bb1-27f85b0362cf",
  "6ed4e295-472c-46c9-91cd-53c4b6415ae1",
] as const;
export function SyntheticCompletion() {
  const [index, setIndex] = useState(0);
  return (
    <div className="access-page" data-fixture={marker}>
      <h1>Synthetic report-completion fixture</h1>
      <p>Synthetic report {index === 0 ? "A" : "B"} completed.</p>
      <button className="button" onClick={() => setIndex(1)}>
        Show next synthetic report
      </button>
      <PostReportSurvey interviewId={reports[index]} />
    </div>
  );
}
const root = document.getElementById("root");
if (!root) throw new Error("Synthetic fixture root is unavailable.");
createRoot(root).render(<SyntheticCompletion />);
