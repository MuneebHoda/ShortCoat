import { useState, type ReactNode } from "react";

import { noticeBlocks, type NoticeBlock } from "./privacy-notice";
import "./access.css";

const blocks = noticeBlocks();
const acknowledgement = blocks.find(
  (block): block is Extract<NoticeBlock, { kind: "acknowledgement" }> =>
    block.kind === "acknowledgement",
)!;

/** The approved notice, word for word, with its acknowledgement (#114). */
export function PrivacyNoticeView({
  state,
  onAcknowledge,
  onContinue,
  signIn,
  account,
}: {
  state: "signed-out" | "loading" | "error" | "required" | "acknowledged";
  onAcknowledge: () => Promise<boolean>;
  onContinue: () => void;
  signIn?: ReactNode;
  /** The account's allowance status, shown under the notice once signed in. */
  account?: ReactNode;
}) {
  const [checked, setChecked] = useState(false);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  return (
    <section
      className="access-page access-privacy"
      aria-labelledby="page-title"
    >
      <div className="access-privacy-content privacy-notice">
        {blocks.map((block, index) => {
          if (block.kind === "title")
            return (
              <h1 key={index} id="page-title" tabIndex={-1}>
                {block.text}
              </h1>
            );
          if (block.kind === "heading")
            return <h2 key={index}>{block.text}</h2>;
          if (block.kind === "paragraph")
            return <p key={index}>{block.text}</p>;
          if (block.kind === "list")
            return (
              <ul key={index}>
                {block.items.map((item) => (
                  <li key={item}>{item}</li>
                ))}
              </ul>
            );
          return null;
        })}
        {state === "signed-out" && signIn}
        {state === "loading" && (
          <p role="status">Checking your privacy acknowledgement…</p>
        )}
        {state === "error" && (
          <p role="alert">
            We could not check your privacy acknowledgement. Please try again.
          </p>
        )}
        {state === "acknowledged" && (
          <>
            <p role="status">You have accepted this notice.</p>
            <button className="button" type="button" onClick={onContinue}>
              Continue to setup <span aria-hidden="true">→</span>
            </button>
          </>
        )}
        {state === "required" && (
          <form
            className="privacy-acknowledgement"
            onSubmit={(event) => {
              event.preventDefault();
              if (!checked || saving) return;
              setSaving(true);
              setFailed(false);
              void onAcknowledge().then((ok) => {
                setSaving(false);
                if (ok) onContinue();
                else setFailed(true);
              });
            }}
          >
            <label>
              <input
                type="checkbox"
                checked={checked}
                onChange={(event) => setChecked(event.target.checked)}
              />
              {acknowledgement.text}
            </label>
            {failed && (
              <p role="alert">
                Your acknowledgement could not be saved. Please try again.
              </p>
            )}
            <button
              className="button"
              type="submit"
              disabled={!checked || saving}
            >
              {saving ? "Saving…" : "Continue to setup"}
            </button>
          </form>
        )}
        {account}
      </div>
    </section>
  );
}
