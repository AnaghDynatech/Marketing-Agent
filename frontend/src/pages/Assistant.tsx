import { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button, Drawer, Modal, TextInput } from "@mantine/core";
import { useMediaQuery } from "@mantine/hooks";
import { IconMessageChatbot, IconMessages, IconNotebook } from "@tabler/icons-react";
import * as api from "../api";
import { useAuth } from "../auth/AuthContext";
import { ChatList } from "../components/assistant/ChatList";
import { Composer } from "../components/assistant/Composer";
import { NotebookPanel } from "../components/assistant/NotebookPanel";
import { Thread, ThreadWelcome } from "../components/assistant/Thread";
import { buildTurns } from "../components/assistant/turns";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { PageHeader } from "../components/ui/PageHeader";
import type { AgentEvent, LiveRun } from "../lib/agentStream";
import { notify } from "../lib/notify";
import { useAssistantRun } from "../lib/useAssistantRun";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

// Panels beside the chat: the chat list from 900px up, the notebook from 1280px up; below that each opens in a
// drawer from the page header.
const WIDE_QUERY = "(min-width: 80em)";
const MEDIUM_QUERY = "(min-width: 56.25em)";
// On a phone the notebook drawer takes the whole width (the 320px chats drawer already fits).
const PHONE_QUERY = "(max-width: 30em)";

export default function Assistant() {
  const { token } = useAuth();
  const navigate = useNavigate();
  const params = useParams();
  const chatId = params.chatId ? Number(params.chatId) : null;
  const wide = useMediaQuery(WIDE_QUERY);
  const medium = useMediaQuery(MEDIUM_QUERY);
  const phone = useMediaQuery(PHONE_QUERY);

  const [chats, setChats] = useState<api.AssistantChat[] | null>(null);
  const [chatsError, setChatsError] = useState<string | null>(null);
  const [chat, setChat] = useState<api.AssistantChatDetail | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const [notebook, setNotebook] = useState<api.AssistantNotebook | null>(null);
  const [notebookError, setNotebookError] = useState<string | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const [sending, setSending] = useState(false);
  const [stopping, setStopping] = useState(false);
  const [lastNotices, setLastNotices] = useState<LiveRun["notices"]>([]);
  const [renaming, setRenaming] = useState<{ chat: api.AssistantChat; title: string } | null>(null);
  const [deleting, setDeleting] = useState<api.AssistantChat | null>(null);
  const [busyDialog, setBusyDialog] = useState(false);
  const [chatsOpen, setChatsOpen] = useState(false);
  const [notebookOpen, setNotebookOpen] = useState(false);

  const chatIdRef = useRef(chatId);
  const started = useRef<{ chat: api.AssistantChatDetail; runId: number } | null>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const composer = useRef<HTMLTextAreaElement>(null);
  const stickToBottom = useRef(true);

  // ---- loading -------------------------------------------------------------

  const loadChats = useCallback(async () => {
    if (!token) return;
    try {
      setChats(await api.listAssistantChats(token));
      setChatsError(null);
    } catch (e) {
      setChatsError(`Couldn't load your chats. ${errorText(e)}`);
    }
  }, [token]);

  const loadNotebook = useCallback(async () => {
    if (!token) return;
    try {
      setNotebook(await api.listAssistantNotes(token, showArchived));
      setNotebookError(null);
    } catch (e) {
      setNotebookError(`Couldn't load the notebook. ${errorText(e)}`);
    }
  }, [token, showArchived]);

  useEffect(() => {
    void loadChats();
  }, [loadChats]);
  useEffect(() => {
    void loadNotebook();
  }, [loadNotebook]);

  const onEvent = useCallback(
    (event: AgentEvent) => {
      if (event.type === "title") {
        setChats((prev) => prev?.map((c) => (c.id === event.conversation_id ? { ...c, title: event.title } : c)) ?? prev);
        setChat((prev) => (prev && prev.id === event.conversation_id ? { ...prev, title: event.title } : prev));
      } else if (event.type === "notebook_updated") {
        void loadNotebook();
      }
    },
    [loadNotebook],
  );

  const run = useAssistantRun({
    token,
    onEvent,
    onEnd: (finished, problem) => {
      const id = chatIdRef.current;
      if (!token || id === null) return;
      const notices = [...finished.notices, ...(problem ? [{ tone: "error" as const, text: problem }] : [])];
      api
        .getAssistantChat(token, id)
        .then((fresh) => {
          if (chatIdRef.current !== id) return;
          setChat(fresh);
          setLastNotices(notices);
          run.clear();
          setStopping(false);
        })
        .catch((e) => {
          if (chatIdRef.current !== id) return;
          setLastNotices([...notices, { tone: "error", text: `Couldn't reload the chat. ${errorText(e)}` }]);
          setStopping(false);
        });
      void loadChats();
    },
  });
  const { live, follow, stopFollowing, clear } = run;

  // Open the chat in the address bar; re-attach to a reply that is still being written.
  useEffect(() => {
    chatIdRef.current = chatId;
    stopFollowing();
    clear();
    setLastNotices([]);
    setChatError(null);
    setStopping(false);
    setChatsOpen(false);
    stickToBottom.current = true;
    if (chatId === null || !token) {
      setChat(null);
      return;
    }
    const fresh = started.current;
    if (fresh && fresh.chat.id === chatId) {
      started.current = null;
      setChat(fresh.chat);
      follow(fresh.runId);
      return;
    }
    let cancelled = false;
    setChat(null);
    api
      .getAssistantChat(token, chatId)
      .then((c) => {
        if (cancelled) return;
        setChat(c);
        if (c.active_run_id !== null) follow(c.active_run_id);
      })
      .catch((e) => {
        if (!cancelled) setChatError(e instanceof api.ApiError && e.status === 404 ? "404" : errorText(e));
      });
    return () => {
      cancelled = true;
    };
  }, [chatId, token, follow, stopFollowing, clear]);

  // ---- sending -------------------------------------------------------------

  const startTurn = async (send: (id: number) => Promise<api.AssistantTurnStart>): Promise<boolean> => {
    if (!token) return false;
    setSending(true);
    setLastNotices([]);
    try {
      if (chat === null) {
        // A new chat is made with its first message.
        const created = await api.createAssistantChat(token);
        const turn = await send(created.id);
        started.current = { chat: { ...created, messages: [turn.message] }, runId: turn.run_id };
        // The list may already hold it, when its first load came back after the chat was made.
        setChats((prev) => [created, ...(prev ?? []).filter((c) => c.id !== created.id)]);
        navigate(`/assistant/${created.id}`);
        return true;
      }
      const turn = await send(chat.id);
      setChat((prev) => {
        if (!prev) return prev;
        const known = prev.messages.some((m) => m.id === turn.message.id);
        const messages = known
          ? prev.messages.map((m) => (m.id === turn.message.id ? turn.message : m))
          : [...prev.messages, turn.message];
        return { ...prev, messages };
      });
      stickToBottom.current = true;
      follow(turn.run_id);
      return true;
    } catch (e) {
      if (e instanceof api.ApiError && e.status === 409) setBusyDialog(true);
      else notify.error({ title: "Couldn't send", message: errorText(e) });
      return false;
    } finally {
      setSending(false);
    }
  };

  const sendText = (text: string) => startTurn((id) => api.sendAssistantMessage(token!, id, text));
  const sendAnswers = (answers: Record<string, string>) =>
    void startTurn((id) => api.answerAssistantQuestions(token!, id, answers));

  const stop = async () => {
    if (!token || !chat) return;
    setStopping(true);
    try {
      await api.stopAssistantReply(token, chat.id);
    } catch (e) {
      setStopping(false);
      notify.error({ title: "Couldn't stop the reply", message: errorText(e) });
    }
  };

  // ---- chats: rename, delete -----------------------------------------------

  const rename = async () => {
    if (!token || !renaming) return;
    try {
      const saved = await api.renameAssistantChat(token, renaming.chat.id, renaming.title.trim());
      setChats((prev) => prev?.map((c) => (c.id === saved.id ? { ...c, title: saved.title } : c)) ?? prev);
      setChat((prev) => (prev && prev.id === saved.id ? { ...prev, title: saved.title } : prev));
      setRenaming(null);
    } catch (e) {
      notify.error({ title: "Couldn't rename the chat", message: errorText(e) });
    }
  };

  const [removing, setRemoving] = useState(false);
  const remove = async () => {
    if (!token || !deleting) return;
    setRemoving(true);
    try {
      await api.deleteAssistantChat(token, deleting.id);
      setChats((prev) => prev?.filter((c) => c.id !== deleting.id) ?? prev);
      if (deleting.id === chatId) navigate("/assistant");
      notify.success({ message: "Chat deleted." });
      setDeleting(null);
    } catch (e) {
      notify.error({ title: "Couldn't delete the chat", message: errorText(e) });
    } finally {
      setRemoving(false);
    }
  };

  // ---- what to show --------------------------------------------------------

  const streaming = live?.status === "streaming";
  const turns = useMemo(() => buildTurns(chat?.messages ?? [], live, lastNotices), [chat, live, lastNotices]);
  const leaf = chat?.messages[chat.messages.length - 1];
  const pendingQuestionId =
    !streaming && leaf?.role === "tool" && leaf.status === "pending" && leaf.meta.questions?.length ? leaf.id : null;

  // Keep the newest words in view while the reply is written, unless the person scrolled up to read.
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el && stickToBottom.current) el.scrollTop = el.scrollHeight;
  }, [turns]);

  // …and when the window (or the composer) changes size.
  useEffect(() => {
    const el = scroller.current;
    if (!el) return;
    const observer = new ResizeObserver(() => {
      if (stickToBottom.current) el.scrollTop = el.scrollHeight;
    });
    observer.observe(el);
    return () => observer.disconnect();
  }, []);

  useEffect(() => {
    if (!streaming && !sending) composer.current?.focus();
  }, [streaming, sending, chatId]);

  const chatList = (
    <ChatList
      chats={chats}
      activeId={chatId}
      liveId={streaming ? chatId : null}
      error={chatsError}
      onRetry={() => void loadChats()}
      onNew={() => {
        setChatsOpen(false);
        navigate("/assistant");
      }}
      onRename={(c) => setRenaming({ chat: c, title: c.title })}
      onDelete={(c) => setDeleting(c)}
    />
  );
  const notebookPanel = (
    <NotebookPanel
      notebook={notebook}
      error={notebookError}
      showArchived={showArchived}
      onShowArchived={setShowArchived}
      onRetry={() => void loadNotebook()}
      onChanged={() => void loadNotebook()}
    />
  );

  let main;
  if (chatError === "404") {
    main = (
      <EmptyPanel
        icon={IconMessages}
        title="Chat not found"
        description="It was deleted, or it belongs to someone else. Chats are private to the person who started them."
        action={<Button onClick={() => navigate("/assistant")}>Start a new chat</Button>}
      />
    );
  } else if (chatError) {
    main = (
      <Notice tone="error" action={<Button size="compact-sm" variant="default" onClick={() => navigate(0)}>Retry</Button>}>
        Couldn't load this chat. {chatError}
      </Notice>
    );
  } else if (chatId !== null && chat === null) {
    main = (
      <div className="ui-thread-loading" aria-busy="true">
        <span className="ui-thinking">Loading the chat…</span>
      </div>
    );
  } else if (turns.length === 0) {
    main = <ThreadWelcome onPick={(text) => void sendText(text)} disabled={sending} />;
  } else {
    main = (
      <Thread
        turns={turns}
        interactiveQuestionId={pendingQuestionId}
        answering={sending}
        onAnswer={sendAnswers}
      />
    );
  }

  const title = chat?.title ?? (chatId === null ? "New chat" : "Assistant");
  return (
    <>
      <PageHeader
        icon={IconMessageChatbot}
        eyebrow="Assistant"
        title={title}
        description="Ask about topics, posts, videos and brand assets. Your chats are private; the notebook is shared."
        actions={
          <>
            {!medium && (
              <Button
                variant="default"
                leftSection={<IconMessages size={18} stroke={1.75} aria-hidden="true" />}
                onClick={() => setChatsOpen(true)}
              >
                Chats
              </Button>
            )}
            {!wide && (
              <Button
                variant="default"
                leftSection={<IconNotebook size={18} stroke={1.75} aria-hidden="true" />}
                onClick={() => setNotebookOpen(true)}
              >
                Notebook
              </Button>
            )}
          </>
        }
      />
      <div className="ui-page-body ui-assistant" data-wide={wide || undefined} data-medium={medium || undefined}>
        {medium && chatList}
        <section className="ui-chat" aria-label="Chat">
          <div
            className="ui-chat-scroll"
            ref={scroller}
            onScroll={(e) => {
              const el = e.currentTarget;
              stickToBottom.current = el.scrollHeight - el.scrollTop - el.clientHeight < 80;
            }}
          >
            {main}
          </div>
          {chatError !== "404" && (
            <Composer
              ref={composer}
              streaming={streaming}
              sending={sending}
              stopping={stopping}
              waitingForAnswers={pendingQuestionId !== null}
              onSend={sendText}
              onStop={() => void stop()}
            />
          )}
        </section>
        {wide && notebookPanel}
      </div>

      <Drawer opened={chatsOpen && !medium} onClose={() => setChatsOpen(false)} title="Your chats" size={320}>
        <div className="ui-assistant-drawer">{chatList}</div>
      </Drawer>
      <Drawer
        opened={notebookOpen && !wide}
        onClose={() => setNotebookOpen(false)}
        title="Notebook"
        position="right"
        size={phone ? "100%" : 400}
      >
        <div className="ui-assistant-drawer">{notebookPanel}</div>
      </Drawer>

      <Modal opened={renaming !== null} onClose={() => setRenaming(null)} title="Rename the chat" size={480} centered>
        {renaming && (
          <form
            className="ui-note-form"
            onSubmit={(e) => {
              e.preventDefault();
              void rename();
            }}
          >
            <TextInput
              label="Name"
              value={renaming.title}
              maxLength={200}
              onChange={(e) => {
                const value = e.currentTarget.value;
                setRenaming((r) => (r ? { ...r, title: value } : r));
              }}
              data-autofocus
            />
            <div className="ui-confirm-footer">
              <Button variant="default" onClick={() => setRenaming(null)}>
                Cancel
              </Button>
              <Button type="submit" disabled={!renaming.title.trim()}>
                Save
              </Button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        opened={deleting !== null}
        title="Delete this chat?"
        confirmLabel="Delete"
        danger
        loading={removing}
        onClose={() => setDeleting(null)}
        onConfirm={() => void remove()}
      >
        “{deleting?.title}” and its messages will be deleted. Notes the Assistant saved from it stay in the notebook.
      </ConfirmDialog>

      <ConfirmDialog
        opened={busyDialog}
        title="Still answering"
        confirmLabel="OK"
        onClose={() => setBusyDialog(false)}
        onConfirm={() => setBusyDialog(false)}
      >
        The Assistant is still answering in this chat. Wait for it to finish, or press Stop.
      </ConfirmDialog>
    </>
  );
}
