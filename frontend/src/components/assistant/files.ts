// Files people add to their chat (backend/agent/files.py): which ones the Assistant reads, how each type looks, and
// gathering them from the file picker, a folder picker, a drop (folders are walked) or a paste.
import {
  IconFile,
  IconFileTypeCsv,
  IconFileTypeDocx,
  IconFileTypePdf,
  IconFileTypePpt,
  IconFileTypeTxt,
  IconFileTypeXls,
  IconMarkdown,
  IconPhoto,
  type Icon,
} from "@tabler/icons-react";

/** The types the server reads (backend/agent/files.py ALLOWED). */
export const FILE_TYPES = ["pdf", "docx", "pptx", "xlsx", "csv", "txt", "md", "png", "jpg", "jpeg", "webp"] as const;
export const ACCEPT = FILE_TYPES.map((t) => `.${t}`).join(",");
export const TYPES_TEXT = "PDF, Word, PowerPoint, Excel, CSV, text and Markdown files, and PNG, JPEG and WebP images";
export const MAX_FILE_BYTES = 10 * 1024 * 1024;
export const MAX_FILES_PER_MESSAGE = 20;
/** A dropped folder is read up to this many files (more than a message can take, so the note can say so). */
const MAX_WALKED = 200;

const ICONS: Record<string, Icon> = {
  pdf: IconFileTypePdf,
  docx: IconFileTypeDocx,
  pptx: IconFileTypePpt,
  xlsx: IconFileTypeXls,
  csv: IconFileTypeCsv,
  txt: IconFileTypeTxt,
  md: IconMarkdown,
  png: IconPhoto,
  jpg: IconPhoto,
  jpeg: IconPhoto,
  webp: IconPhoto,
};

export function extensionOf(name: string): string {
  const dot = name.lastIndexOf(".");
  return dot > 0 ? name.slice(dot + 1).toLowerCase() : "";
}

export function fileIcon(ext: string): Icon {
  return ICONS[ext] ?? IconFile;
}

/** A file picked, dropped or pasted, with the folder it came from when a folder was added ("Q4/specs"). */
export interface Picked {
  file: File;
  folder: string | null;
}

/** Files a folder holds that nobody means to send: the system's own and Office's lock files. */
function isClutter(name: string): boolean {
  return name.startsWith(".") || name.startsWith("~$") || /^(thumbs\.db|desktop\.ini)$/i.test(name);
}

/** From an <input type="file">: a folder picker gives each file its path in the folder. */
export function fromInput(list: FileList | null): Picked[] {
  return [...(list ?? [])].map((file) => {
    const path = file.webkitRelativePath || "";
    const cut = path.lastIndexOf("/");
    return { file, folder: cut > 0 ? path.slice(0, cut) : null };
  });
}

function readEntries(reader: FileSystemDirectoryReader): Promise<FileSystemEntry[]> {
  return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
}

function fileOf(entry: FileSystemFileEntry): Promise<File> {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

async function walk(entry: FileSystemEntry, folder: string | null, out: Picked[]): Promise<void> {
  if (out.length >= MAX_WALKED || isClutter(entry.name)) return;
  if (entry.isFile) {
    try {
      out.push({ file: await fileOf(entry as FileSystemFileEntry), folder });
    } catch {
      // a file the browser can't open (moved or locked meanwhile) is left out
    }
    return;
  }
  if (!entry.isDirectory) return;
  const inside = folder ? `${folder}/${entry.name}` : entry.name;
  const reader = (entry as FileSystemDirectoryEntry).createReader();
  // readEntries gives a folder's entries in batches: read until a batch is empty.
  for (;;) {
    let batch: FileSystemEntry[];
    try {
      batch = await readEntries(reader);
    } catch {
      return;
    }
    if (!batch.length) return;
    for (const e of batch) await walk(e, inside, out);
  }
}

/** Files dropped on the chat; a dropped folder is walked, keeping each file's folder. */
export async function fromDrop(data: DataTransfer): Promise<Picked[]> {
  // The entries must be taken while the drop event runs; they can be read afterwards.
  const entries = [...data.items]
    .filter((item) => item.kind === "file")
    .map((item) => item.webkitGetAsEntry?.() ?? null)
    .filter((e): e is FileSystemEntry => e !== null);
  if (!entries.length) return [...data.files].map((file) => ({ file, folder: null }));
  const out: Picked[] = [];
  for (const entry of entries) await walk(entry, null, out);
  return out;
}

/** Whether a drag carries files (not text or a link dragged from the page). */
export function dragHasFiles(data: DataTransfer | null): boolean {
  return Boolean(data && [...data.types].includes("Files"));
}

function names(list: string[]): string {
  const shown = list.slice(0, 3).map((n) => `“${n}”`);
  const more = list.length - shown.length;
  if (more > 0) return `${shown.join(", ")} and ${more} more`;
  return shown.length > 1 ? `${shown.slice(0, -1).join(", ")} and ${shown[shown.length - 1]}` : shown[0];
}

/** The files that can be added (`room`: how many more the message can take), and a sentence about the others. */
export function sortPicked(picked: Picked[], room: number): { ok: Picked[]; note: string | null } {
  const ok: Picked[] = [];
  const wrongType: string[] = [];
  const tooLarge: string[] = [];
  const empty: string[] = [];
  const noRoom: string[] = [];
  for (const p of picked) {
    const name = p.file.name;
    if (isClutter(name)) continue;
    if (!(FILE_TYPES as readonly string[]).includes(extensionOf(name))) wrongType.push(name);
    else if (p.file.size > MAX_FILE_BYTES) tooLarge.push(name);
    else if (p.file.size === 0) empty.push(name);
    else if (ok.length >= room) noRoom.push(name);
    else ok.push(p);
  }
  const parts: string[] = [];
  if (wrongType.length) parts.push(`${names(wrongType)}: the Assistant reads ${TYPES_TEXT}`);
  if (tooLarge.length) parts.push(`${names(tooLarge)}: larger than 10 MB`);
  if (empty.length) parts.push(`${names(empty)}: empty`);
  if (noRoom.length) parts.push(`${names(noRoom)}: a message takes at most ${MAX_FILES_PER_MESSAGE} files`);
  return { ok, note: parts.length ? `Not added. ${parts.join(". ")}.` : null };
}

/** Saves a downloaded file under its own name. */
export function saveBlob(blob: Blob, name: string) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = name;
  document.body.appendChild(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1_000);
}
