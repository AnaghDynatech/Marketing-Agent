import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useMemo,
  useRef,
  useState,
  type CSSProperties,
  type DragEvent,
} from "react";
import { useNavigate, useParams } from "react-router-dom";
import { Button, Drawer, Modal, TextInput } from "@mantine/core";
import { useElementSize, useLocalStorage, useMediaQuery } from "@mantine/hooks";
import { IconFileUpload, IconLayoutSidebarRightExpand, IconMessageChatbot, IconMessages } from "@tabler/icons-react";
import * as api from "../api";
import { useAuth } from "../auth/AuthContext";
import { ChatList } from "../components/assistant/ChatList";
import { imageRequest, type CommandContext } from "../components/assistant/commands";
import { Composer } from "../components/assistant/Composer";
import { dragHasFiles, fromDrop, TYPES_TEXT } from "../components/assistant/files";
import { FilesTab } from "../components/assistant/FilesTab";
import { outgoingMessage, withOutgoing, type Outgoing, type Reply } from "../components/assistant/outgoing";
import { chatFocus, touchKey } from "../components/assistant/focus";
import { NotebookPanel } from "../components/assistant/NotebookPanel";
import { PostTab, type PostTabChange, type PostTabDraft, type PostTabImage } from "../components/assistant/PostTab";
import { quoteBlock, type ParagraphQuote } from "../components/assistant/quote";
import { Thread, ThreadWelcome } from "../components/assistant/Thread";
import { TopicTab } from "../components/assistant/TopicTab";
import { usePromptHistory } from "../components/assistant/history";
import {
  buildTurns,
  cardVideoIds,
  linkedinChanges,
  postListCount,
  reviewCardCount,
} from "../components/assistant/turns";
import { usePostRequests } from "../components/assistant/usePostRequests";
import { WorkPanel, type PanelTab } from "../components/assistant/WorkPanel";
import { ConfirmDialog } from "../components/ui/ConfirmDialog";
import { EmptyPanel } from "../components/ui/EmptyPanel";
import { Notice } from "../components/ui/Notice";
import { PageHeader } from "../components/ui/PageHeader";
import { ACTION_TOOLS, type AgentEvent, type LiveRun } from "../lib/agentStream";
import { notify } from "../lib/notify";
import { canRemoveFromLinkedIn } from "../lib/status";
import { dropCopies } from "../lib/cache";
import { useApprovedPosts } from "../lib/useApprovedPosts";
import { useAssistantRun } from "../lib/useAssistantRun";
import { useChatFiles } from "../lib/useChatFiles";
import { useReviewDecision } from "../components/useReviewDecision";
import { useChatVideos } from "../lib/useChatVideos";
import { useKeptList } from "../lib/useKeptList";
import { usePendingReviews } from "../lib/usePendingReviews";
import { scheduleChecks, useScheduleChecks } from "../lib/useScheduleChecks";

const errorText = (e: unknown) => (e instanceof Error ? e.message : String(e));

// What sits beside the chat follows the page's own width (folding the app's menu gives more room): the work panel
// (post · topic · files · notebook) from PANEL_AT, the chat list too from BOTH_AT, the chat list alone (panel closed) from
// LIST_AT. What doesn't fit opens in a drawer from the page header.
const LIST_AT = 720;
const PANEL_AT = 980;
const BOTH_AT = 1300;
const LIST_WIDTH = 264;
const GAP = 14;
const GUTTERS = 48; // the page body's padding, left and right
const CHAT_MIN = 420; // the panel never squeezes the chat below this
const PANEL_MIN = 360;
const PANEL_DEFAULT = 440;
// On a phone the panel's drawer takes the whole width (the 320px chats drawer already fits).
const PHONE_QUERY = "(max-width: 30em)";

export default function Assistant() {
  const { token, user } = useAuth();
  const navigate = useNavigate();
  const params = useParams();
  const chatId = params.chatId ?? null;
  const phone = useMediaQuery(PHONE_QUERY);
  const { ref: bodyRef, width: measured } = useElementSize<HTMLDivElement>();

  const [chats, setChats] = useState<api.AssistantChat[] | null>(null);
  const [chatsError, setChatsError] = useState<string | null>(null);
  const [chat, setChat] = useState<api.AssistantChatDetail | null>(null);
  const [chatError, setChatError] = useState<string | null>(null);
  const [notebookError, setNotebookError] = useState<string | null>(null);
  const [showArchived, setShowArchived] = useState(false);
  const notebookFilters = useMemo<api.NotebookFilters>(() => ({ includeArchived: showArchived }), [showArchived]);
  const [notebook, setNotebook] = useKeptList(notebookFilters, api.peekAssistantNotes);
  const [sending, setSending] = useState(false);
  // What was just sent, shown in the chat until the server has saved it.
  const [outgoing, setOutgoing] = useState<Outgoing | null>(null);
  const [stopping, setStopping] = useState(false);
  const [lastNotices, setLastNotices] = useState<LiveRun["notices"]>([]);
  const [renaming, setRenaming] = useState<{ chat: api.AssistantChat; title: string } | null>(null);
  const [deleting, setDeleting] = useState<api.AssistantChat | null>(null);
  const [busyDialog, setBusyDialog] = useState(false);
  const [chatsOpen, setChatsOpen] = useState(false);
  const [panelDrawer, setPanelDrawer] = useState(false);
  const [panelOpen, setPanelOpen] = useLocalStorage({ key: "assistant-panel-open", defaultValue: true });
  const [panelWidth, setPanelWidth] = useLocalStorage({ key: "assistant-panel-width", defaultValue: PANEL_DEFAULT });
  // What the person picked in the panel; it holds until the Assistant works on something else (the key changes).
  const [tabPick, setTabPick] = useState<{ chat: string | null; key: string; tab: PanelTab } | null>(null);
  const [pick, setPick] = useState<{ chat: string | null; key: string; post?: number; topic?: number } | null>(null);
  const [postTopic, setPostTopic] = useState<{ postId: number; topicId: number | null } | null>(null);
  const [noteEditing, setNoteEditing] = useState(false);
  // Notes the Assistant saved or changed while this chat is open, marked New in the notebook.
  const [newNotes, setNewNotes] = useState<{ chat: string | null; ids: Set<number> }>({ chat: null, ids: new Set() });
  // The paragraph the person pointed at in the Post tab ("Ask about this"): their next message in that chat is about it.
  const [quote, setQuote] = useState<{ chat: string | null; quote: ParagraphQuote } | null>(null);
  // The post and version the Post tab shows, for the message box's "/" commands.
  const [shownVersion, setShownVersion] = useState<{ postId: number; version: number; hasImage: boolean } | null>(null);

  const chatIdRef = useRef(chatId);
  const started = useRef<{ chat: api.AssistantChatDetail; runId: number } | null>(null);
  // A chat made for the first file added in a new chat: opened without loading it.
  const drafted = useRef<api.AssistantChat | null>(null);
  const creating = useRef<Promise<string> | null>(null);
  const [creatingChat, setCreatingChat] = useState(false);
  const [dragging, setDragging] = useState(false);
  const dragDepth = useRef(0);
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
      setNotebook(await api.listAssistantNotes(token, notebookFilters));
      setNotebookError(null);
    } catch (e) {
      setNotebookError(`Couldn't load the notebook. ${errorText(e)}`);
    }
  }, [token, notebookFilters, setNotebook]);

  // The topics the person selected (the ones they like), the same in every chat.
  const [selectedTopics, setSelectedTopics] = useState<ReadonlySet<number> | null>(() => {
    const copy = api.peekSelectedTopics();
    return copy && new Set(copy.data.topic_ids);
  });
  const loadSelected = useCallback(async () => {
    if (!token) return;
    try {
      setSelectedTopics(new Set((await api.getSelectedTopics(token)).topic_ids));
    } catch {
      // Select stays off until they load: with the next topics card, or when the page opens again.
    }
  }, [token]);
  const selectTopic = async (topicId: number, selected: boolean) => {
    if (!token) return;
    const mark = (on: boolean) =>
      setSelectedTopics((prev) => {
        const next = new Set(prev ?? []);
        if (on) next.add(topicId);
        else next.delete(topicId);
        return next;
      });
    mark(selected); // at once; put back if it can't be saved
    try {
      await api.selectTopic(token, topicId, selected);
      mark(selected); // again: the selection may have been read just before the change
    } catch (e) {
      mark(!selected);
      notify.error({ title: "Couldn't save your selection", message: errorText(e) });
    }
  };

  useEffect(() => {
    void loadChats();
  }, [loadChats]);
  useEffect(() => {
    void loadSelected();
  }, [loadSelected]);
  useEffect(() => {
    void loadNotebook();
  }, [loadNotebook]);

  const onEvent = useCallback(
    (event: AgentEvent) => {
      // An agent made or changed something: the browser's copies of the lists and posts may be out of date.
      if (event.type === "tool_result" && ACTION_TOOLS.has(event.name)) dropCopies();
      if (event.type === "title") {
        setChats((prev) => prev?.map((c) => (c.id === event.conversation_id ? { ...c, title: event.title } : c)) ?? prev);
        setChat((prev) => (prev && prev.id === event.conversation_id ? { ...prev, title: event.title } : prev));
      } else if (event.type === "notebook_updated") {
        const chat = chatIdRef.current;
        const noteId = event.note_id;
        if (noteId !== undefined) {
          setNewNotes((prev) => ({ chat, ids: new Set([...(prev.chat === chat ? prev.ids : []), noteId]) }));
        }
        dropCopies();
        void loadNotebook(); // a content setting too: the notebook's Content rules read it again
      } else if (event.type === "selection_updated" || (event.type === "card" && event.card.kind === "topics")) {
        if (event.type === "selection_updated") dropCopies();
        void loadSelected();
      }
    },
    [loadNotebook, loadSelected],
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
    setOutgoing(null);
    setChatError(null);
    setStopping(false);
    setChatsOpen(false);
    setPanelDrawer(false);
    stickToBottom.current = true;
    if (chatId === null || !token) {
      setChat(null);
      return;
    }
    const draft = drafted.current;
    if (draft && draft.id === chatId) {
      drafted.current = null;
      setChat({ ...draft, messages: [] });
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

  // ---- files ---------------------------------------------------------------

  // Files belong to a chat: the first file added in a new chat makes the chat (and opens it).
  const ensureChat = useCallback(async (): Promise<string> => {
    if (chatIdRef.current !== null) return chatIdRef.current;
    if (!token) throw new Error("Sign in again to add files.");
    if (!creating.current) {
      setCreatingChat(true);
      creating.current = api
        .createAssistantChat(token)
        .then((created) => {
          drafted.current = created;
          chatIdRef.current = created.id;
          setChats((prev) => [created, ...(prev ?? []).filter((c) => c.id !== created.id)]);
          navigate(`/assistant/${created.id}`);
          return created.id;
        })
        .finally(() => {
          creating.current = null;
          setCreatingChat(false);
        });
    }
    return creating.current;
  }, [token, navigate]);

  const chatFiles = useChatFiles({ token, chatId, ensureChat });
  const filesBusy = chatFiles.busy || creatingChat;

  // ---- sending -------------------------------------------------------------

  const startTurn = async (
    reply: Reply,
    send: (id: string) => Promise<api.AssistantTurnStart>,
    { onStarted, fromBox = false }: { onStarted?: (turn: api.AssistantTurnStart) => void; fromBox?: boolean } = {},
  ): Promise<boolean> => {
    if (!token) return false;
    const messages = chat?.messages ?? [];
    setSending(true);
    setOutgoing({ message: outgoingMessage(messages[messages.length - 1], reply), fromBox });
    stickToBottom.current = true;
    setLastNotices([]);
    try {
      if (chatId === null) {
        // A new chat is made with its first message.
        const created = await api.createAssistantChat(token);
        const turn = await send(created.id);
        onStarted?.(turn);
        // The list may already hold it, when its first load came back after the chat was made.
        setChats((prev) => [created, ...(prev ?? []).filter((c) => c.id !== created.id)]);
        if (chatIdRef.current !== null) return true; // the person opened another chat meanwhile: they stay there
        started.current = { chat: { ...created, messages: [turn.message] }, runId: turn.run_id };
        navigate(`/assistant/${created.id}`);
        return true;
      }
      const turn = await send(chatId);
      onStarted?.(turn);
      if (chatIdRef.current !== chatId) return true; // another chat is open now: this one shows the reply when opened
      setOutgoing(null);
      setChat((prev) => {
        if (!prev) return prev;
        const known = prev.messages.some((m) => m.id === turn.message.id);
        const messages = known
          ? prev.messages.map((m) => (m.id === turn.message.id ? turn.message : m))
          : [...prev.messages, turn.message];
        return { ...prev, messages };
      });
      if (chat === null) {
        // Sent while the chat was still loading: what was being read may not hold this message yet.
        const fresh = await api.getAssistantChat(token, chatId).catch(() => null); // the message was sent all the same
        if (chatIdRef.current !== chatId) return true;
        if (fresh) setChat(fresh);
      }
      follow(turn.run_id);
      return true;
    } catch (e) {
      setOutgoing(null);
      if (e instanceof api.ApiError && e.status === 409) setBusyDialog(true);
      else notify.error({ title: "Couldn't send", message: errorText(e) });
      return false;
    } finally {
      setSending(false);
    }
  };

  const activeQuote = quote && quote.chat === chatId ? quote.quote : null;
  // `alone`: a card's button sent it, so what waits in the message box (files, a quoted paragraph) stays there.
  const sendText = (text: string, alone = false) => {
    const fileIds = alone ? [] : chatFiles.pendingIds;
    // A message about a paragraph the person pointed at starts with it, quoted (the Assistant changes only that one).
    const about = alone ? null : activeQuote;
    const body = about ? quoteBlock(about) + text : text;
    return startTurn(
      { text: body, files: (chatFiles.files ?? []).filter((f) => fileIds.includes(f.id)) },
      (id) => api.sendAssistantMessage(token!, id, body, fileIds),
      {
        fromBox: !alone,
        onStarted: (turn) => {
          if (fileIds.length) chatFiles.markSent(turn.message.id, fileIds);
        },
      },
    ).then((ok) => {
      if (ok && about) setQuote(null);
      // Refused (a file was removed or sent in another tab): show the chat's files as they are now.
      if (!ok && fileIds.length) void chatFiles.reload();
      return ok;
    });
  };
  const sendAnswers = (answers: Record<string, string>) =>
    void startTurn({ answers }, (id) => api.answerAssistantQuestions(token!, id, answers));
  const decide = (approved: boolean) =>
    void startTurn({ approved }, (id) => api.confirmAssistantAction(token!, id, approved));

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
  const turns = useMemo(
    () => buildTurns(withOutgoing(chat?.messages ?? [], outgoing), live, lastNotices, outgoing !== null),
    [chat, live, lastNotices, outgoing],
  );
  const history = usePromptHistory(token, chatId, turns);
  const { decision, dialogs: decisionDialogs } = useReviewDecision(token);
  // The app itself said whether something scheduled here went out: the cards and the Post tab read where it is now.
  const checks = useMemo(() => scheduleChecks(chat?.messages ?? []), [chat]);
  useScheduleChecks(token, chat, streaming || sending, (fresh) => {
    dropCopies();
    setChat(fresh);
    void loadChats();
  });
  const { videos, dialogs: videoDialogs } = useChatVideos(
    token,
    [...cardVideoIds(turns), ...checks.flatMap((c) => (c.kind === "video" ? [[c.id]] : []))],
    decision,
  );
  const pendingReviews = usePendingReviews(token, reviewCardCount(turns), decision.decided);
  const approvedPosts = useApprovedPosts(postListCount(turns), linkedinChanges(turns) + checks.length);
  const { requests: postRequests, dialog: scheduleDialog } = usePostRequests((text) => void sendText(text, true), {
    disabled: streaming || sending,
    mayRemove: canRemoveFromLinkedIn(user?.role),
  });
  const leaf = chat?.messages[chat.messages.length - 1];
  const waiting = !streaming && outgoing === null && leaf?.role === "tool" && leaf.status === "pending" ? leaf : null;
  const pendingQuestionId = waiting?.meta.questions?.length ? waiting.id : null;
  const pendingConfirmId = waiting?.meta.confirm && !waiting.meta.confirm.decision ? waiting.id : null;
  // A post being made or changed can't be cut off halfway: Stop takes effect after it.
  const actionRunning = Boolean(
    live?.steps.some((s) => s.tools.some((t) => t.status === "running" && ACTION_TOOLS.has(t.name))),
  );

  const running = (name: string) =>
    Boolean(live?.steps.some((s) => s.tools.some((t) => t.status === "running" && t.name === name)));
  const agentRunning = running("run_research") ? "research" : running("run_video_agent") ? "videos" : null;

  // ---- the work panel: what the chat is working on --------------------------

  const focus = useMemo(() => chatFocus(chat?.messages ?? [], live), [chat, live]);
  const making = live?.steps.flatMap((s) => s.tools).find((t) => t.name === "generate_post" && t.status === "running");
  const makingSince = making?.startedAt ?? null;
  // The edit written last in this reply: the Post tab shows its words in place while they come (and until the post is
  // read again), and the tab follows each new edit.
  const editTool = live?.steps
    .flatMap((s) => s.tools)
    .filter((t) => t.draft)
    .pop();
  const editDraft: PostTabDraft | null = editTool?.draft
    ? { ...editTool.draft, finished: editTool.status !== "running" }
    : null;
  // The image being made, or made last in this reply: the Post tab shows its progress where the image goes.
  const imageTool = live?.steps
    .flatMap((s) => s.tools)
    .filter((t) => t.name === "generate_image" && t.status !== "error")
    .pop();
  const imageMaking: PostTabImage | null =
    imageTool?.postId !== undefined && imageTool.versionNumber !== undefined
      ? {
          postId: imageTool.postId,
          version: imageTool.versionNumber,
          since: imageTool.startedAt,
          step: imageTool.progress?.[imageTool.progress.length - 1]?.text ?? null,
          finished: imageTool.status !== "running",
        }
      : null;
  // The latest before-and-after in this reply: the Post tab marks the paragraphs it put in.
  const lastChange = useMemo(() => {
    let found: PostTabChange | null = null;
    for (const step of live?.steps ?? []) {
      for (const [i, card] of step.cards.entries()) {
        if (!card.change) continue;
        const key = `${live?.runId}:${step.key}:${i}`;
        found = { key, postId: card.post_id, version: card.version_number, parts: card.change.parts };
      }
    }
    return found;
  }, [live]);
  const lastKey =
    touchKey(focus.last) + (makingSince !== null ? "|making" : "") + (editTool ? `|edit:${editTool.id}` : "");
  const picked = pick && pick.chat === chatId && pick.key === lastKey ? pick : null;
  const shownPost =
    focus.posts.find((p) => p.postId === picked?.post) ?? focus.posts[focus.posts.length - 1] ?? null;
  const shownPostTopic = postTopic && shownPost && postTopic.postId === shownPost.postId ? postTopic.topicId : null;
  const topicIds = [...focus.topics];
  if (shownPostTopic !== null && !topicIds.includes(shownPostTopic)) topicIds.push(shownPostTopic);
  const shownTopicId =
    picked?.topic ??
    (focus.last?.kind === "topic" ? focus.last.topicId : null) ??
    shownPostTopic ??
    focus.topics[focus.topics.length - 1] ??
    null;
  const autoTab: PanelTab =
    makingSince !== null || focus.last?.kind === "post" ? "post" : focus.last?.kind === "topic" ? "topic" : "notebook";
  const tab: PanelTab = noteEditing
    ? "notebook"
    : tabPick && tabPick.chat === chatId && tabPick.key === lastKey
      ? tabPick.tab
      : autoTab;
  const noteCount = notebook ? notebook.notes.filter((n) => n.status !== "archived").length : undefined;
  const newNoteIds = newNotes.chat === chatId ? newNotes.ids : undefined;
  const onPostTopic = useCallback((postId: number, topicId: number | null) => setPostTopic({ postId, topicId }), []);
  const onShownVersion = useCallback(
    (postId: number, version: number, hasImage: boolean) => setShownVersion({ postId, version, hasImage }),
    [],
  );
  const askAbout = useCallback((q: ParagraphQuote) => {
    setQuote({ chat: chatIdRef.current, quote: q });
    setPanelDrawer(false);
    requestAnimationFrame(() => composer.current?.focus());
  }, []);
  const commandPostId = shownPost?.postId ?? null;
  const commandVersion = shownPost
    ? shownVersion?.postId === shownPost.postId
      ? shownVersion.version
      : shownPost.versionNumber
    : null;
  const commandHasImage = shownPost !== null && shownVersion?.postId === shownPost.postId && shownVersion.hasImage;
  const chatHasFiles = Boolean(chatFiles.files?.length);
  const commandContext = useMemo<CommandContext>(
    () => ({
      post: commandPostId === null ? null : { id: commandPostId, version: commandVersion, hasImage: commandHasImage },
      hasFiles: chatHasFiles,
    }),
    [commandPostId, commandVersion, commandHasImage, chatHasFiles],
  );

  // Layout, from the page's own width (a guess from the window until it is measured).
  const bodyWidth = measured || (typeof window === "undefined" ? 1200 : window.innerWidth - 300);
  const panelFits = bodyWidth >= PANEL_AT;
  const panelBeside = panelFits && panelOpen;
  const listBeside = bodyWidth >= LIST_AT && (!panelBeside || bodyWidth >= BOTH_AT);
  const room = bodyWidth - GUTTERS - GAP - (listBeside ? LIST_WIDTH + GAP : 0) - CHAT_MIN;
  const panelMax = Math.max(PANEL_MIN, Math.min(Math.round(bodyWidth * 0.6), room));
  const clampWidth = (w: number) => Math.round(Math.min(panelMax, Math.max(PANEL_MIN, w)));
  const width = clampWidth(panelWidth);

  // A new post, or an image being made, opens the panel beside the chat, if it was closed.
  const madeKey = live?.steps.flatMap((s) => s.cards).filter((c) => c.action === "made").map((c) => c.post_id).join(",");
  useEffect(() => {
    if (madeKey || imageTool?.id) setPanelOpen(true);
  }, [madeKey, imageTool?.id, setPanelOpen]);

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

  // Back to the message box after a reply, unless a question card is waiting: it takes the keys then.
  useEffect(() => {
    if (!streaming && !sending && pendingQuestionId === null) composer.current?.focus();
  }, [streaming, sending, chatId, pendingQuestionId]);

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
  const workPanel = (beside: boolean) => (
    <WorkPanel
      tab={tab}
      onTab={(t) => setTabPick({ chat: chatId, key: lastKey, tab: t })}
      counts={{ files: chatFiles.files?.length || undefined, notebook: noteCount }}
      post={
        <PostTab
          posts={focus.posts}
          postId={shownPost?.postId ?? null}
          versionNumber={shownPost?.versionNumber ?? null}
          reloadKey={`${shownPost?.postId ?? ""}:${shownPost?.cards ?? 0}:${checks.length}`}
          makingSince={makingSince}
          draft={editDraft}
          change={lastChange}
          onSelectPost={(id) => setPick({ chat: chatId, key: lastKey, post: id })}
          onTopic={onPostTopic}
          onShown={onShownVersion}
          onAskAbout={askAbout}
          image={imageMaking}
          onMakeImage={(id, version) => void sendText(imageRequest(id, version), true)}
          requests={postRequests}
          makeImageDisabled={streaming || sending || waiting !== null}
        />
      }
      topic={
        <TopicTab
          topics={topicIds}
          topicId={shownTopicId}
          onSelectTopic={(id) => setPick({ chat: chatId, key: lastKey, post: picked?.post, topic: id })}
        />
      }
      files={
        <FilesTab
          files={chatFiles.files}
          hasChat={chatId !== null}
          error={chatFiles.error}
          onRetry={() => void chatFiles.reload()}
          onAdd={(picked) => void chatFiles.add(picked)}
          onDownload={(file) => void chatFiles.download(file)}
          onRemove={chatFiles.remove}
        />
      }
      notebook={
        <NotebookPanel
          notebook={notebook}
          error={notebookError}
          showArchived={showArchived}
          onShowArchived={setShowArchived}
          onRetry={() => void loadNotebook()}
          onChanged={() => void loadNotebook()}
          newIds={newNoteIds}
          onEditingChange={setNoteEditing}
        />
      }
      onClose={beside ? () => setPanelOpen(false) : undefined}
      resize={beside ? { width, min: PANEL_MIN, max: panelMax, onWidth: (w) => setPanelWidth(clampWidth(w)) } : undefined}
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
  } else if (chatId !== null && chat === null && outgoing === null) {
    main = (
      <div className="ui-thread-loading" aria-busy="true">
        <span className="ui-thinking">Loading the chat…</span>
      </div>
    );
  } else if (turns.length === 0) {
    main = <ThreadWelcome onPick={(text) => void sendText(text)} disabled={sending || filesBusy} />;
  } else {
    main = (
      <Thread
        turns={turns}
        interactiveQuestionId={pendingQuestionId}
        interactiveConfirmId={pendingConfirmId}
        answering={sending}
        onAnswer={sendAnswers}
        onDecide={decide}
        onMakePost={(id) => void sendText(`Make a LinkedIn post from topic ${id}.`, true)}
        onSelectTopic={(id, selected) => void selectTopic(id, selected)}
        selectedTopics={selectedTopics}
        videos={videos}
        pendingReviews={pendingReviews}
        approvedPosts={approvedPosts}
        postRequests={postRequests}
        decision={decision}
        onWriteCaption={(id) => void sendText(`Write the LinkedIn caption for video ${id}.`, true)}
        busy={streaming || sending}
        onOpenFile={(file) => void chatFiles.download(file)}
      />
    );
  }

  // Files dropped on the chat (a folder's files too) go into the message box.
  const canDrop = chatError !== "404";
  const dropHandlers = canDrop
    ? {
        onDragEnter: (e: DragEvent) => {
          if (!dragHasFiles(e.dataTransfer)) return;
          e.preventDefault();
          dragDepth.current += 1;
          setDragging(true);
        },
        onDragOver: (e: DragEvent) => {
          if (!dragHasFiles(e.dataTransfer)) return;
          e.preventDefault();
          e.dataTransfer.dropEffect = "copy";
        },
        onDragLeave: () => {
          dragDepth.current = Math.max(0, dragDepth.current - 1);
          if (dragDepth.current === 0) setDragging(false);
        },
        onDrop: (e: DragEvent) => {
          if (!dragHasFiles(e.dataTransfer)) return;
          e.preventDefault();
          dragDepth.current = 0;
          setDragging(false);
          void fromDrop(e.dataTransfer).then((picked) => chatFiles.add(picked));
        },
      }
    : {};

  const title = chat?.title ?? (chatId === null ? "New chat" : "Assistant");
  return (
    <>
      <PageHeader
        icon={IconMessageChatbot}
        eyebrow="Assistant"
        title={title}
        description="Ask about topics, posts, videos and your own files, or have it make and edit posts. Your chats and files are private; the notebook is shared."
        actions={
          <>
            {!listBeside && (
              <Button
                variant="default"
                leftSection={<IconMessages size={18} stroke={1.75} aria-hidden="true" />}
                onClick={() => setChatsOpen(true)}
              >
                Chats
              </Button>
            )}
            {!panelBeside && (
              <Button
                variant="default"
                leftSection={<IconLayoutSidebarRightExpand size={18} stroke={1.75} aria-hidden="true" />}
                onClick={() => (panelFits ? setPanelOpen(true) : setPanelDrawer(true))}
              >
                Show panel
              </Button>
            )}
          </>
        }
      />
      <div
        ref={bodyRef}
        className="ui-page-body ui-assistant"
        data-list={listBeside || undefined}
        data-panel={panelBeside || undefined}
        style={{ "--panel-width": `${width}px` } as CSSProperties}
      >
        {listBeside && chatList}
        <section className="ui-chat" aria-label="Chat" {...dropHandlers}>
          {dragging && (
            <div className="ui-chat-drop" aria-hidden="true">
              <IconFileUpload size={28} stroke={1.75} />
              <p className="ui-chat-drop-title">Drop files or folders to add them</p>
              <p className="ui-chat-drop-text">{TYPES_TEXT}, up to 10 MB each. They go with your next message.</p>
            </div>
          )}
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
              waitingForGoAhead={pendingConfirmId !== null}
              stoppingAfterAction={stopping && actionRunning}
              stoppingAgent={stopping ? agentRunning : null}
              // What is on its way left the box already.
              files={outgoing?.fromBox ? chatFiles.chips.filter((c) => c.status !== "ready") : chatFiles.chips}
              filesBusy={filesBusy}
              fileNote={chatFiles.note}
              quote={outgoing?.fromBox ? null : activeQuote}
              commandContext={commandContext}
              history={history}
              onDismissFileNote={chatFiles.dismissNote}
              onAddFiles={(picked) => void chatFiles.add(picked)}
              onRemoveFile={(file) => void chatFiles.removeChip(file)}
              onClearQuote={() => setQuote(null)}
              onNewChat={() => navigate("/assistant")}
              onSend={(text) => sendText(text)}
              onStop={() => void stop()}
            />
          )}
        </section>
        {panelBeside && workPanel(true)}
      </div>

      <Drawer opened={chatsOpen && !listBeside} onClose={() => setChatsOpen(false)} title="Your chats" size={320}>
        <div className="ui-assistant-drawer">{chatList}</div>
      </Drawer>
      <Drawer
        opened={panelDrawer && !panelFits}
        onClose={() => setPanelDrawer(false)}
        title="Post, topic, files and notebook"
        position="right"
        size={phone ? "100%" : 460}
      >
        <div className="ui-assistant-drawer">{!panelFits && workPanel(false)}</div>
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

      {scheduleDialog}
      {videoDialogs}
      {decisionDialogs}
    </>
  );
}
