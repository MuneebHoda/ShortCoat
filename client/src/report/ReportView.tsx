import {
  useEffect,
  useMemo,
  useRef,
  useState,
  useSyncExternalStore,
} from "react";
import type { ReportController } from "./controller";
import {
  buildReportDocument,
  defaultReportOptions,
  type ReportDocument,
  type ReportOptions,
} from "./model";
import "./report.css";
import { createPDFTask, type PDFTask } from "./export";

export function ReportView({
  controller,
  options = defaultReportOptions,
}: {
  controller: ReportController;
  options?: ReportOptions;
}) {
  const state = useSyncExternalStore(controller.subscribe, controller.snapshot);
  const lifetime = useRef(0);
  const document = useMemo(
    () =>
      state.envelope ? buildReportDocument(state.envelope, options) : null,
    [state.envelope, options],
  );
  useEffect(() => {
    const generation = ++lifetime.current;
    const clear = () => controller.dispose();
    const finish = () => {
      if (lifetime.current === generation) controller.dispose();
    };
    window.addEventListener("pagehide", clear);
    return () => {
      window.removeEventListener("pagehide", clear);
      queueMicrotask(finish);
    };
  }, [controller]);
  useEffect(() => {
    if (document) controller.viewed();
  }, [controller, document]);
  useEffect(() => {
    if (!document || state.downloadStarted) return;
    const warn = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [document, state.downloadStarted]);
  if (!document) {
    const messages = {
      waiting: [
        "Waiting for interview feedback",
        "Your report will be prepared when the interview ends.",
      ],
      preparing: [
        "Preparing your report",
        "Keep this tab open while your feedback is prepared and delivered.",
      ],
      invalid: [
        "Report could not be validated",
        "This delivery was not accepted. A valid resend can still arrive while this tab remains connected.",
      ],
      error: [
        "Report delivery ended",
        "The connection ended before a valid report arrived. No report can be recovered from storage.",
      ],
      unavailable: [
        "No report available",
        "Reports exist only in the original tab until you leave. A closed report cannot be recovered.",
      ],
      received: ["No report available", "No validated report is available."],
    };
    const [title, text] = messages[state.phase];
    return (
      <section className="report-page" aria-label="Practice report">
        <h1 id="page-title" tabIndex={-1}>
          {title}
        </h1>
        <p
          role={
            state.phase === "invalid" || state.phase === "error"
              ? "alert"
              : "status"
          }
        >
          {text}
        </p>
      </section>
    );
  }
  return (
    <section className="report-page" aria-label="Practice report">
      <header className="report-heading">
        <p className="eyebrow">Your practice · Reflection</p>
        <h1 id="page-title" tabIndex={-1}>
          {document.title}
        </h1>
        <p role="status">{document.status}</p>
      </header>
      <PDFDownload
        key={state.envelope!.deliveryId + JSON.stringify(options)}
        document={document}
        onDownload={controller.downloaded}
      />
      <p className="report-memory">
        This report stays only in this tab until you leave. Download your PDF to
        keep a copy. Check that it opens before closing this tab.
      </p>
      <div className="report-sections">
        {document.sections.map((section, index) => (
          <section className="report-section" key={index}>
            <h2>{section.title}</h2>
            {section.paragraphs.map((text, i) => (
              <p key={i}>{text}</p>
            ))}
            {section.bullets?.length ? (
              <ul>
                {section.bullets.map((text, i) => (
                  <li key={i}>{text}</li>
                ))}
              </ul>
            ) : null}
            {section.quotes?.map((quote, i) => (
              <blockquote key={i}>
                <p>{quote.text}</p>
                <cite>Transcript · {quote.segmentId}</cite>
              </blockquote>
            ))}
            {section.sampleAnswer && (
              <details>
                <summary>Full sample answer</summary>
                <p>{section.sampleAnswer}</p>
              </details>
            )}
          </section>
        ))}
      </div>
      <details className="report-transcript">
        <summary>
          Full transcript appendix ({document.transcript.length} turns)
        </summary>
        {document.transcript.map((turn) => (
          <div key={turn.id}>
            <h3>
              {turn.speaker === "student" ? "You" : "Interviewer"}
              {turn.typed ? " · typed" : ""}
            </h3>
            <p>{turn.text}</p>
          </div>
        ))}
        {!document.transcript.length && <p>No transcript is available.</p>}
      </details>
    </section>
  );
}

function PDFDownload({
  document,
  onDownload,
}: {
  document: ReportDocument;
  onDownload: () => void;
}) {
  const [url, setUrl] = useState<string>();
  const [phase, setPhase] = useState<"idle" | "preparing" | "error">("idle");
  const [started, setStarted] = useState(false);
  const busy = useRef(false);
  const generation = useRef(0);
  const ownedUrl = useRef<string | undefined>(undefined);
  const task = useRef<PDFTask | undefined>(undefined);
  useEffect(() => {
    const current = ++generation.current;
    const clear = () => {
      generation.current++;
      task.current?.cancel();
      task.current = undefined;
      if (ownedUrl.current) URL.revokeObjectURL(ownedUrl.current);
      ownedUrl.current = undefined;
      setUrl(undefined);
    };
    window.addEventListener("pagehide", clear);
    const finish = () => {
      if (generation.current === current) clear();
    };
    return () => {
      window.removeEventListener("pagehide", clear);
      // Strict Mode replay may retain the component; only the final cleanup owns it.
      queueMicrotask(finish);
    };
  }, []);
  async function prepare() {
    if (busy.current) return;
    busy.current = true;
    setPhase("preparing");
    const current = generation.current;
    try {
      task.current = createPDFTask(document);
      const blob = await task.current.result;
      task.current = undefined;
      if (current !== generation.current) return;
      const value = URL.createObjectURL(blob);
      ownedUrl.current = value;
      setUrl(value);
      setPhase("idle");
    } catch {
      if (current === generation.current) setPhase("error");
    } finally {
      task.current = undefined;
      busy.current = false;
    }
  }
  return (
    <div className="report-download">
      {url ? (
        <>
          <a
            className="button"
            href={url}
            download={document.filename}
            onClick={() => {
              onDownload();
              setStarted(true);
            }}
          >
            Download PDF
          </a>
          <a
            className="text-link"
            href={url}
            target="_blank"
            rel="noopener noreferrer"
          >
            Open PDF in a new tab
          </a>
        </>
      ) : (
        <button
          className="button"
          disabled={phase === "preparing"}
          onClick={() => void prepare()}
        >
          {phase === "preparing" ? "Preparing PDF…" : "Download PDF"}
        </button>
      )}
      {url && !started && (
        <p role="status">
          PDF ready. Select Download PDF to save it, or Open PDF to use your
          browser’s sharing options.
        </p>
      )}
      {started && (
        <p role="status">
          Download requested. Check your browser’s downloads or open the PDF and
          choose Save or Share. This page cannot verify a file was saved.
        </p>
      )}
      {phase === "error" && (
        <p role="alert">
          The PDF could not be prepared. Your report is still here; try Download
          PDF again.
        </p>
      )}
    </div>
  );
}
