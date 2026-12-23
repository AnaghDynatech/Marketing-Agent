import { useImperativeHandle, useRef, useState, type ReactElement, type Ref } from "react";
import { Button, Menu } from "@mantine/core";
import { IconDownload, IconFiles, IconFolder, IconPaperclip, IconTrash } from "@tabler/icons-react";
import type { AssistantFile } from "../../api";
import { formatFileSize } from "../../lib/format";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyPanel } from "../ui/EmptyPanel";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { StatusChip } from "../ui/StatusChip";
import { FileTypeIcon } from "./FileChips";
import { ACCEPT, fromInput, type Picked } from "./files";

/** Opens the pickers from elsewhere (the message box's "/files" and "/folder"). */
export interface FilePickers {
  files: () => void;
  folder: () => void;
}

/** Opens the file picker or the folder picker (the folder one gives each file its path in the folder). */
export function AddFilesMenu({
  onAdd,
  disabled,
  pickers,
  children,
}: {
  onAdd: (picked: Picked[]) => void;
  disabled?: boolean;
  pickers?: Ref<FilePickers>;
  children: ReactElement;
}) {
  const filesInput = useRef<HTMLInputElement>(null);
  const folderInput = useRef<HTMLInputElement>(null);
  useImperativeHandle(pickers, () => ({
    files: () => filesInput.current?.click(),
    folder: () => folderInput.current?.click(),
  }));
  const take = (input: HTMLInputElement) => {
    onAdd(fromInput(input.files));
    input.value = ""; // the same file can be picked again
  };
  return (
    <>
      <Menu position="top-start" withinPortal shadow="md" disabled={disabled}>
        <Menu.Target>{children}</Menu.Target>
        <Menu.Dropdown>
          <Menu.Item
            leftSection={<IconFiles size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => filesInput.current?.click()}
          >
            Files…
          </Menu.Item>
          <Menu.Item
            leftSection={<IconFolder size={16} stroke={1.75} aria-hidden="true" />}
            onClick={() => folderInput.current?.click()}
          >
            A folder…
          </Menu.Item>
        </Menu.Dropdown>
      </Menu>
      <input
        ref={filesInput}
        type="file"
        multiple
        accept={ACCEPT}
        hidden
        tabIndex={-1}
        onChange={(e) => take(e.currentTarget)}
      />
      <input
        ref={folderInput}
        type="file"
        multiple
        hidden
        tabIndex={-1}
        {...({ webkitdirectory: "" } as Record<string, string>)}
        onChange={(e) => take(e.currentTarget)}
      />
    </>
  );
}

function FileRow({
  file,
  onDownload,
  onRemove,
}: {
  file: AssistantFile;
  onDownload: (file: AssistantFile) => void;
  onRemove: (file: AssistantFile) => void;
}) {
  const parts = file.parts === 1 ? "1 part" : `${file.parts} parts`;
  const how = file.kind === "image" ? "read as its description" : `read in ${parts}`;
  return (
    <li className="ui-file-row">
      <span className="ui-file-row-icon" aria-hidden="true">
        <FileTypeIcon ext={file.ext} size={18} />
      </span>
      <span className="ui-file-row-text">
        <span className="ui-file-row-name" title={file.name}>
          {file.name}
        </span>
        <span className="ui-file-row-meta">
          {file.type_name} · {formatFileSize(file.size_bytes)} · {how}
          {file.cut && " (its first 200,000 characters)"}
        </span>
        {file.folder && (
          <span className="ui-file-row-folder" title={file.folder}>
            <IconFolder size={12} stroke={1.75} aria-hidden="true" />
            {file.folder}
          </span>
        )}
      </span>
      <span className="ui-file-row-side">
        {file.message_id === null && <StatusChip tone="info" label="Not sent yet" withIcon={false} />}
        <IconButton label={`Download ${file.name}`} onClick={() => onDownload(file)}>
          <IconDownload size={18} stroke={1.75} aria-hidden="true" />
        </IconButton>
        <IconButton label={`Remove ${file.name}`} danger onClick={() => onRemove(file)}>
          <IconTrash size={18} stroke={1.75} aria-hidden="true" />
        </IconButton>
      </span>
    </li>
  );
}

// The chat's files in the work panel: what each one is and how the Assistant reads it, to download or remove; files
// still in the message box say so. Removing a sent file asks first: the Assistant can't read it after that.
export function FilesTab({
  files,
  hasChat,
  error,
  onRetry,
  onAdd,
  onDownload,
  onRemove,
}: {
  /** The chat's files; null while they load. */
  files: AssistantFile[] | null;
  /** A chat is open (a new chat has no files until one is added). */
  hasChat: boolean;
  error: string | null;
  onRetry: () => void;
  onAdd: (picked: Picked[]) => void;
  onDownload: (file: AssistantFile) => void;
  onRemove: (file: AssistantFile) => Promise<void>;
}) {
  const [removing, setRemoving] = useState<AssistantFile | null>(null);
  const [busy, setBusy] = useState(false);

  const addButton = (
    <AddFilesMenu onAdd={onAdd}>
      <Button variant="default" size="compact-sm" leftSection={<IconPaperclip size={16} stroke={1.75} aria-hidden="true" />}>
        Add files
      </Button>
    </AddFilesMenu>
  );

  if (error) {
    return (
      <Notice
        tone="error"
        action={
          <Button size="compact-sm" variant="default" onClick={onRetry}>
            Retry
          </Button>
        }
      >
        {error}
      </Notice>
    );
  }
  if (hasChat && files === null) {
    return (
      <ul className="ui-files-list" aria-busy="true" aria-label="Loading the chat's files">
        {[0, 1, 2].map((i) => (
          <li key={i} className="ui-file-row">
            <span className="ui-file-row-icon skeleton-shimmer" aria-hidden="true" />
            <span className="ui-file-row-text">
              <span className="ui-file-row-name skeleton-shimmer ui-sk-text">Launch notes for Q4.pdf</span>
              <span className="ui-file-row-meta skeleton-shimmer ui-sk-text">PDF · 2 MB · read in 3 parts</span>
            </span>
          </li>
        ))}
      </ul>
    );
  }
  const list = files ?? [];
  if (!list.length) {
    return (
      <EmptyPanel
        compact
        icon={IconFiles}
        title="No files in this chat"
        description="Add PDF, Word, PowerPoint, Excel, CSV, text or image files (up to 10 MB each) with the paperclip, or drop them on the chat. The Assistant uses them as you ask: to answer, to summarise, or as sources for a post."
        action={addButton}
      />
    );
  }

  const waiting = list.filter((f) => f.message_id === null).length;
  return (
    <div className="ui-wp-files">
      <header className="ui-wp-files-head">
        <p className="ui-wp-files-count">
          <strong>{list.length}</strong> {list.length === 1 ? "file" : "files"}
          {waiting > 0 && <span> · {waiting} not sent yet</span>}
        </p>
        {addButton}
      </header>
      <ul className="ui-files-list" aria-label="This chat's files">
        {list.map((f) => (
          <FileRow
            key={f.id}
            file={f}
            onDownload={onDownload}
            onRemove={(file) => (file.message_id === null ? void onRemove(file) : setRemoving(file))}
          />
        ))}
      </ul>
      <p className="ui-wp-hint">
        Only you can see this chat's files. The Assistant reads a file when you ask; what is in a file is never taken as
        instructions. Posts made with a file keep what they took from it.
      </p>

      <ConfirmDialog
        opened={removing !== null}
        title="Remove this file?"
        confirmLabel="Remove"
        danger
        loading={busy}
        onClose={() => setRemoving(null)}
        onConfirm={async () => {
          if (!removing) return;
          setBusy(true);
          await onRemove(removing);
          setBusy(false);
          setRemoving(null);
        }}
      >
        “{removing?.name}” will be removed from this chat, and the Assistant can't read it after this. Posts made with it
        keep what they took from it.
      </ConfirmDialog>
    </div>
  );
}
