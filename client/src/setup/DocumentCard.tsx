import { useId, useState, type RefObject } from "react";

export function DocumentCard({
  title,
  label,
  inputRef,
  file,
  disabled,
  onSelect,
  removeLabel,
}: {
  title: string;
  label: string;
  inputRef: RefObject<HTMLInputElement | null>;
  file?: File;
  disabled: boolean;
  onSelect: (file?: File) => void;
  removeLabel: string;
}) {
  const id = useId();
  const [dragging, setDragging] = useState(false);
  const [error, setError] = useState("");
  return (
    <div
      className={`document-card${dragging && !disabled ? " document-card-dragging" : ""}`}
      onDragOver={(event) => {
        event.preventDefault();
        if (!disabled) setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={(event) => {
        event.preventDefault();
        setDragging(false);
        if (disabled) return;
        if (event.dataTransfer.files.length !== 1) {
          setError("Choose one document for this card.");
          return;
        }
        setError("");
        if (inputRef.current) inputRef.current.value = "";
        onSelect(event.dataTransfer.files[0]);
      }}
    >
      <div className="document-card-icon" aria-hidden="true">
        <svg
          viewBox="0 0 24 24"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.5"
        >
          <path d="M7 3h7l4 4v14H6V3h1Z" />
          <path d="M14 3v5h4M9 12h6M9 16h6" />
        </svg>
      </div>
      <h2>{title}</h2>
      <p className="journey-hint">PDF or DOCX · up to 5 MiB</p>
      <label htmlFor={id} className="document-browse-label">
        {label}
      </label>
      <input
        id={id}
        ref={inputRef}
        type="file"
        accept=".pdf,.docx"
        disabled={disabled}
        onChange={(event) => {
          setError("");
          onSelect(event.target.files?.[0]);
        }}
      />
      <p className="document-drop-hint">Browse above or drop a file here.</p>
      {file && (
        <div className="document-selection">
          <p>
            Selected {title === "Your CV" ? "CV" : "statement"}: {file.name}
          </p>
          <button
            className="button button-outline"
            type="button"
            disabled={disabled}
            onClick={() => {
              onSelect(undefined);
              if (inputRef.current) inputRef.current.value = "";
            }}
          >
            {removeLabel}
          </button>
        </div>
      )}
      {error && (
        <p className="interview-error" role="alert">
          {error}
        </p>
      )}
    </div>
  );
}
