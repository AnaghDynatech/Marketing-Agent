import { useId, useRef, useState, type DragEvent, type ReactNode } from "react";
import { IconUpload, IconX } from "@tabler/icons-react";

// A file picker you can also drop onto. Empty: a dashed drop area. With a file: a row with a
// preview, the file name and a one-line description (`meta`), a remove button, and a hint that a
// new file replaces it. `accept` is the same string an <input type="file"> takes.
export function FileDropzone({
  file,
  onChange,
  accept,
  preview,
  meta,
  hint,
  disabled,
}: {
  file: File | null;
  onChange: (file: File | null) => void;
  accept: string;
  /** Small image shown next to the file name (checkerboard behind it). */
  preview?: ReactNode;
  /** "PNG · 600 × 600 · 84 KB" */
  meta?: string;
  /** Empty-state sentence, e.g. "Image, SVG, font or PDF brand guide". */
  hint?: string;
  disabled?: boolean;
}) {
  const inputRef = useRef<HTMLInputElement>(null);
  const inputId = useId();
  const [dragging, setDragging] = useState(false);

  // Same rule as the browser's own accept list: extensions, MIME types and "image/*".
  function allowed(f: File) {
    const rules = accept.split(",").map((r) => r.trim().toLowerCase());
    const name = f.name.toLowerCase();
    return rules.some((r) =>
      r.startsWith(".") ? name.endsWith(r) : r.endsWith("/*") ? f.type.startsWith(r.slice(0, -1)) : f.type === r,
    );
  }

  function onDrop(e: DragEvent) {
    e.preventDefault();
    setDragging(false);
    if (disabled) return;
    const dropped = e.dataTransfer.files?.[0];
    if (dropped && allowed(dropped)) onChange(dropped);
  }

  const browse = (label: string) => (
    <button type="button" className="ui-dropzone-browse" onClick={() => inputRef.current?.click()} disabled={disabled}>
      {label}
    </button>
  );

  return (
    <div
      className="ui-dropzone"
      data-dragging={dragging || undefined}
      onDragOver={(e) => {
        e.preventDefault();
        if (!disabled) setDragging(true);
      }}
      onDragLeave={() => setDragging(false)}
      onDrop={onDrop}
    >
      <input
        ref={inputRef}
        id={inputId}
        className="sr-only"
        type="file"
        accept={accept}
        tabIndex={-1}
        aria-label="Choose a file"
        onChange={(e) => {
          const picked = e.currentTarget.files?.[0] ?? null;
          if (picked) onChange(picked);
          e.currentTarget.value = "";
        }}
      />
      {file ? (
        <>
          <div className="ui-dropzone-file">
            <span className="ui-dropzone-thumb" aria-hidden="true">
              {preview}
            </span>
            <div className="ui-dropzone-file-text">
              <p className="ui-dropzone-name" title={file.name}>
                {file.name}
              </p>
              {meta && <p className="ui-dropzone-meta">{meta}</p>}
            </div>
            <button
              type="button"
              className="ui-dropzone-remove"
              aria-label="Remove file"
              onClick={() => onChange(null)}
              disabled={disabled}
            >
              <IconX size={20} stroke={1.75} aria-hidden="true" />
            </button>
          </div>
          <p className="ui-dropzone-hint">
            <IconUpload size={16} stroke={1.75} aria-hidden="true" />
            Drop another file here, or {browse("browse")} to replace it
          </p>
        </>
      ) : (
        <div className="ui-dropzone-empty">
          <span className="ui-dropzone-icon" aria-hidden="true">
            <IconUpload size={22} stroke={1.75} />
          </span>
          <p className="ui-dropzone-title">
            Drop a file here, or {browse("browse")}
          </p>
          {hint && <p className="ui-dropzone-sub">{hint}</p>}
        </div>
      )}
    </div>
  );
}
