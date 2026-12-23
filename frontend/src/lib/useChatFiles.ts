// The files of the open Assistant chat: the ones on the server (sent with a message, or waiting in the message box)
// and the ones being uploaded, three at a time. A file the server refuses stays in the message box with the reason
// until the person removes it or sends the message. A new chat is made by `ensureChat` when the first file is added:
// a file always belongs to a chat (backend/app/routers/assistant.py).
//
// The server's list is read when a chat opens (the remote database takes a second or two). What happened in this tab
// since (files uploaded, removed, sent) is laid over it, so nothing flickers while a list is on its way and a list
// that left before a change can't undo it.
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import * as api from "../api";
import { extensionOf, MAX_FILES_PER_MESSAGE, saveBlob, sortPicked, type Picked } from "../components/assistant/files";
import { notify } from "./notify";

const PARALLEL = 3;

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

interface Upload {
  key: string;
  /** The order it was added in: its chip keeps that place in the message box, also once it is uploaded. */
  seq: number;
  chatId: number;
  file: File;
  folder: string | null;
  status: "waiting" | "uploading" | "error";
  error?: string;
}

/** One file in the message box: being uploaded, refused (with the reason), or ready to be sent. */
export interface ComposerFile {
  key: string;
  name: string;
  folder: string | null;
  ext: string;
  size: number;
  status: "uploading" | "ready" | "error";
  error?: string;
}

export function useChatFiles({
  token,
  chatId,
  ensureChat,
}: {
  token: string | null;
  chatId: number | null;
  /** The open chat's id, making the chat first when none is open (a new chat). */
  ensureChat: () => Promise<number>;
}) {
  // The server's list for one chat, and what this tab did since.
  const [loaded, setLoaded] = useState<{ chat: number; files: api.AssistantFile[] } | null>(null);
  const [uploaded, setUploaded] = useState<{ file: api.AssistantFile; seq: number }[]>([]);
  const [removed, setRemoved] = useState<ReadonlySet<number>>(new Set());
  const [sent, setSent] = useState<ReadonlyMap<number, number>>(new Map());
  const [error, setError] = useState<{ chat: number; text: string } | null>(null);
  const [uploads, setUploads] = useState<Upload[]>([]);
  const [note, setNote] = useState<{ chat: number | null; text: string } | null>(null);

  const chatRef = useRef(chatId);
  const loadSeq = useRef(0);
  const appliedSeq = useRef(0);
  const queue = useRef<Upload[]>([]);
  const active = useRef(0);
  const seq = useRef(0);
  /** Uploads removed from the message box while on their way: deleted on the server once they land. */
  const dropped = useRef(new Set<string>());

  // ---- the chat's files on the server ----------------------------------------

  const reload = useCallback(async () => {
    const chat = chatRef.current;
    if (!token || chat === null) return;
    const mine = ++loadSeq.current;
    try {
      const files = await api.listAssistantFiles(token, chat);
      // A list that left before a newer one came back is older news.
      if (chatRef.current !== chat || mine <= appliedSeq.current) return;
      appliedSeq.current = mine;
      setLoaded({ chat, files });
      setError(null);
    } catch (e) {
      if (chatRef.current !== chat || mine <= appliedSeq.current) return;
      setError({ chat, text: `Couldn't load this chat's files. ${errorText(e)}` });
    }
  }, [token]);

  useEffect(() => {
    chatRef.current = chatId;
    if (chatId !== null) void reload();
  }, [chatId, reload]);

  // Files uploaded in this tab keep the place they were added in; the ones added before come first, oldest first.
  const placeOf = useMemo(() => new Map(uploaded.map((u) => [u.file.id, u.seq])), [uploaded]);

  const files = useMemo(() => {
    if (chatId === null) return null;
    const own = uploaded.filter((u) => u.file.conversation_id === chatId).map((u) => u.file);
    const base = loaded && loaded.chat === chatId ? loaded.files : null;
    if (base === null && !own.length) return null;
    const byId = new Map<number, api.AssistantFile>();
    // The server's list wins for the files it holds (sent in another tab, say); it may not hold the newest uploads yet.
    for (const f of [...own, ...(base ?? [])]) if (!removed.has(f.id)) byId.set(f.id, f);
    return [...byId.values()]
      .map((f) => (sent.has(f.id) && f.message_id === null ? { ...f, message_id: sent.get(f.id)! } : f))
      .sort((a, b) => (placeOf.get(a.id) ?? -1) - (placeOf.get(b.id) ?? -1) || a.id - b.id);
  }, [chatId, loaded, uploaded, removed, sent, placeOf]);

  // ---- uploading --------------------------------------------------------------

  const update = (key: string, change: Partial<Upload> | null) =>
    setUploads((prev) =>
      change ? prev.map((u) => (u.key === key ? { ...u, ...change } : u)) : prev.filter((u) => u.key !== key),
    );

  const run = async (item: Upload) => {
    if (!token || dropped.current.has(item.key)) return;
    update(item.key, { status: "uploading" });
    try {
      const saved = await api.uploadAssistantFile(token, item.chatId, item.file, item.folder);
      update(item.key, null);
      if (dropped.current.has(item.key)) {
        // Removed while it was on its way: remove it on the server too.
        void api.deleteAssistantFile(token, saved.id).catch(() => undefined);
        return;
      }
      setUploaded((prev) => [...prev, { file: saved, seq: item.seq }]);
    } catch (e) {
      if (dropped.current.has(item.key)) return;
      update(item.key, { status: "error", error: errorText(e) });
    }
  };

  const pump = () => {
    while (active.current < PARALLEL && queue.current.length) {
      const next = queue.current.shift()!;
      active.current += 1;
      void run(next).finally(() => {
        active.current -= 1;
        pump();
      });
    }
  };

  const pending = useMemo(() => (files ?? []).filter((f) => f.message_id === null), [files]);
  const mine = useMemo(() => uploads.filter((u) => u.chatId === chatId), [uploads, chatId]);
  const busy = mine.some((u) => u.status !== "error");

  /** Adds picked files to the message box (and uploads them); the ones that can't be added are named in `note`. */
  const add = async (picked: Picked[]) => {
    if (!token || !picked.length) return;
    const room = MAX_FILES_PER_MESSAGE - pending.length - mine.filter((u) => u.status !== "error").length;
    const { ok, note: why } = sortPicked(picked, Math.max(0, room));
    setNote(why ? { chat: chatRef.current, text: why } : null);
    if (!ok.length) return;
    let chat: number;
    try {
      chat = await ensureChat();
    } catch (e) {
      notify.error({ title: "Couldn't add the files", message: errorText(e) });
      return;
    }
    if (why) setNote({ chat, text: why });
    const items: Upload[] = ok.map((p) => {
      const n = ++seq.current;
      return { key: `u${n}`, seq: n, chatId: chat, file: p.file, folder: p.folder, status: "waiting" };
    });
    setUploads((prev) => [...prev, ...items]);
    queue.current.push(...items);
    pump();
  };

  /** Removes a file from the chat (and the server). */
  const remove = async (file: api.AssistantFileRef) => {
    if (!token) return;
    setRemoved((prev) => new Set([...prev, file.id]));
    try {
      await api.deleteAssistantFile(token, file.id);
    } catch (e) {
      if (!(e instanceof api.ApiError && e.status === 404)) {
        setRemoved((prev) => new Set([...prev].filter((id) => id !== file.id)));
        notify.error({ title: `Couldn't remove ${file.name}`, message: errorText(e) });
      }
    }
  };

  /** Removes a file from the message box: drops its upload, or removes it from the server. */
  const removeChip = async (chip: ComposerFile) => {
    if (uploads.some((u) => u.key === chip.key)) {
      dropped.current.add(chip.key);
      queue.current = queue.current.filter((u) => u.key !== chip.key);
      update(chip.key, null);
      return;
    }
    const file = (files ?? []).find((f) => `f${f.id}` === chip.key);
    if (file) await remove(file);
  };

  /** Files `ids` went with message `messageId`: out of the message box, with the refused ones. */
  const markSent = (messageId: number, ids: number[]) => {
    setSent((prev) => new Map([...prev, ...ids.map((id) => [id, messageId] as const)]));
    setUploads((prev) => prev.filter((u) => !(u.chatId === chatRef.current && u.status === "error")));
    setNote(null);
  };

  const download = async (file: api.AssistantFileRef) => {
    if (!token) return;
    try {
      saveBlob(await api.downloadAssistantFile(token, file.id), file.name);
    } catch (e) {
      notify.error({ title: `Couldn't download ${file.name}`, message: errorText(e) });
    }
  };

  const chips: ComposerFile[] = [
    ...pending.map((f) => ({
      place: placeOf.get(f.id) ?? -1,
      chip: {
        key: `f${f.id}`,
        name: f.name,
        folder: f.folder,
        ext: f.ext,
        size: f.size_bytes,
        status: "ready" as const,
      },
    })),
    ...mine.map((u) => ({
      place: u.seq,
      chip: {
        key: u.key,
        name: u.file.name,
        folder: u.folder,
        ext: extensionOf(u.file.name),
        size: u.file.size,
        status: u.status === "error" ? ("error" as const) : ("uploading" as const),
        error: u.error,
      },
    })),
  ]
    // A stable sort: the files added before keep their oldest-first order.
    .sort((a, b) => a.place - b.place)
    .map((c) => c.chip);

  return {
    /** The open chat's files, the oldest first; null while they load. */
    files,
    error: error && error.chat === chatId ? error.text : null,
    reload,
    /** What the message box shows. */
    chips,
    /** The files waiting to go with the next message. */
    pendingIds: pending.map((f) => f.id),
    /** Files are still uploading: Send waits. */
    busy,
    /** Why some picked files were not added. */
    note: note && note.chat === chatId ? note.text : null,
    dismissNote: () => setNote(null),
    add,
    removeChip,
    remove,
    markSent,
    download,
  };
}
