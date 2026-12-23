import { createElement } from "react";
import { Loader } from "@mantine/core";
import { IconAlertCircle, IconX } from "@tabler/icons-react";
import type { AssistantFileRef } from "../../api";
import { formatFileSize } from "../../lib/format";
import type { ComposerFile } from "../../lib/useChatFiles";
import { fileIcon } from "./files";

/** Why the server refused a file, without repeating its name: "invoice.pdf isn't a real PDF file." reads "This file
 * isn't a real PDF file." under the name. */
function reason(f: ComposerFile): string {
  const text = f.error ?? "Couldn't add it.";
  if (text.startsWith(`${f.name}: `)) {
    const rest = text.slice(f.name.length + 2);
    return rest.charAt(0).toUpperCase() + rest.slice(1);
  }
  return text.startsWith(`${f.name} `) ? `This file ${text.slice(f.name.length + 1)}` : text;
}

/** A file type's icon (PDF, Word, image…). */
export function FileTypeIcon({ ext, size = 16 }: { ext: string; size?: number }) {
  return createElement(fileIcon(ext), { size, stroke: 1.75, "aria-hidden": true });
}

// The files in the message box: each with its type, name and size, "Uploading…" while it goes up, the reason when the
// server can't use it, and × to remove it. Hovering a file shows the folder it came from.
export function ComposerFiles({ files, onRemove }: { files: ComposerFile[]; onRemove: (file: ComposerFile) => void }) {
  if (!files.length) return null;
  return (
    <ul className="ui-file-chips" aria-label="Files to send">
      {files.map((f) => {
        const where = f.folder ? `${f.folder}/${f.name}` : f.name;
        return (
          <li
            key={f.key}
            className="ui-file-chip"
            data-status={f.status}
            title={f.status === "error" ? `${where}\n${reason(f)}` : where}
            aria-busy={f.status === "uploading" || undefined}
          >
            <span className="ui-file-chip-icon" aria-hidden="true">
              {f.status === "uploading" ? (
                <Loader size={14} />
              ) : f.status === "error" ? (
                <IconAlertCircle size={16} stroke={1.75} />
              ) : (
                <FileTypeIcon ext={f.ext} />
              )}
            </span>
            <span className="ui-file-chip-text">
              <span className="ui-file-chip-name">{f.name}</span>
              <span className="ui-file-chip-meta">
                {f.status === "uploading"
                  ? "Uploading…"
                  : f.status === "error"
                    ? reason(f)
                    : formatFileSize(f.size)}
              </span>
            </span>
            <button
              type="button"
              className="ui-file-chip-remove"
              aria-label={`Remove ${f.name}`}
              title={`Remove ${f.name}`}
              onClick={() => onRemove(f)}
            >
              <IconX size={14} stroke={2} aria-hidden="true" />
            </button>
          </li>
        );
      })}
    </ul>
  );
}

// The files sent with a message (or with a reply to a question or a "Go ahead?" card). Each downloads the file; one
// removed from the chat since can't be downloaded any more and says so when tried.
export function SentFiles({
  files,
  onOpen,
  label = "Files sent",
}: {
  files: AssistantFileRef[];
  onOpen?: (file: AssistantFileRef) => void;
  label?: string;
}) {
  if (!files.length) return null;
  return (
    <ul className="ui-file-chips" data-sent aria-label={label}>
      {files.map((f) => {
        const body = (
          <>
            <span className="ui-file-chip-icon" aria-hidden="true">
              <FileTypeIcon ext={f.ext} />
            </span>
            <span className="ui-file-chip-text">
              <span className="ui-file-chip-name">{f.name}</span>
              <span className="ui-file-chip-meta">
                {f.type_name} · {formatFileSize(f.size_bytes)}
              </span>
            </span>
          </>
        );
        const where = f.folder ? `${f.folder}/${f.name}` : f.name;
        return (
          <li key={f.id}>
            {onOpen ? (
              <button type="button" className="ui-file-chip" title={`Download ${where}`} onClick={() => onOpen(f)}>
                {body}
              </button>
            ) : (
              <span className="ui-file-chip" title={where}>
                {body}
              </span>
            )}
          </li>
        );
      })}
    </ul>
  );
}
