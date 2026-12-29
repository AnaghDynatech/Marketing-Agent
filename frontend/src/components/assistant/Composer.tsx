import { forwardRef, useId, useMemo, useRef, useState } from "react";
import { Loader, Textarea, Tooltip } from "@mantine/core";
import { useHotkeys, useMergedRef } from "@mantine/hooks";
import { IconArrowUp, IconPlayerStopFilled, IconPlus, IconQuote, IconSlash, IconX } from "@tabler/icons-react";
import type { ComposerFile } from "../../lib/useChatFiles";
import { IconButton } from "../ui/IconButton";
import { commandList, matchCommands, type Command, type CommandContext } from "./commands";
import { caretEdge } from "./caret";
import { ComposerFiles } from "./FileChips";
import { AddFilesMenu, type FilePickers } from "./FilesTab";
import { type Picked } from "./files";
import { joinPrompts } from "./history";
import type { ParagraphQuote } from "./quote";
import { SlashMenu } from "./SlashMenu";

const MAX_CHARS = 20_000;
// "/" at the start of the message, and what is typed after it up to the first space: the commands list is open.
const TYPED_COMMAND_RE = /^\/(\S*)$/;

// Where the person writes, as in Claude: one rounded box with the paragraph they pointed at, the files, the text, and
// a row of tools under it ("+" adds files or a folder, "/" lists the commands, the round button sends). Enter sends,
// Shift+Enter starts a new line; typing "/" at the start lists the commands. Send waits until the files are uploaded,
// and a message can be files alone. While the Assistant is answering, Stop takes the place of Send; while it waits for
// answers, what is sent here is taken as the answer; while it waits for a go-ahead, it means "not that, do this".
// Alt+X puts the cursor here from anywhere on the page. The up arrow, on the first line, brings back the person's earlier
// messages one by one, to send again or change; the down arrow goes back towards what they were typing.
export const Composer = forwardRef<
  HTMLTextAreaElement,
  {
    streaming: boolean;
    sending: boolean;
    waitingForAnswers: boolean;
    waitingForGoAhead: boolean;
    stopping: boolean;
    /** Stop was pressed while a post is being made or changed: that step finishes first. */
    stoppingAfterAction: boolean;
    /** Stop was pressed while the Research or Video Agent runs: it stops at its next step. */
    stoppingAgent: "research" | "videos" | null;
    /** The files in the message box. */
    files: ComposerFile[];
    /** Some files are still uploading. */
    filesBusy: boolean;
    /** Why some picked files were not added. */
    fileNote: string | null;
    /** The paragraph the person pointed at in the Post tab: the message is about it. */
    quote: ParagraphQuote | null;
    /** What the "/" commands may name (the post shown in the work panel). */
    commandContext: CommandContext;
    /** The person's earlier messages, oldest first. */
    history: string[];
    onDismissFileNote: () => void;
    onAddFiles: (picked: Picked[]) => void;
    onRemoveFile: (file: ComposerFile) => void;
    onClearQuote: () => void;
    onNewChat: () => void;
    onSend: (text: string) => Promise<boolean>;
    onStop: () => void;
  }
>(function Composer(
  {
    streaming,
    sending,
    waitingForAnswers,
    waitingForGoAhead,
    stopping,
    stoppingAfterAction,
    stoppingAgent,
    files,
    filesBusy,
    fileNote,
    quote,
    commandContext,
    history,
    onDismissFileNote,
    onAddFiles,
    onRemoveFile,
    onClearQuote,
    onNewChat,
    onSend,
    onStop,
  },
  ref,
) {
  const [text, setText] = useState("");
  const [focused, setFocused] = useState(false);
  // The commands list opened with the "/" button over a message that doesn't start with "/".
  const [byButton, setByButton] = useState(false);
  // Esc closed the list over this text: it stays closed while the person goes on typing the same thing.
  const [dismissed, setDismissed] = useState<string | null>(null);
  const [active, setActive] = useState(0);
  const input = useRef<HTMLTextAreaElement>(null);
  const merged = useMergedRef(ref, input);
  const pickers = useRef<FilePickers>(null);
  const menuId = useId();
  // What was sent from this box, also as an answer, so it comes back first. And the walk through earlier messages, while
  // the arrows are used: where it is, and what was being typed (after the newest one).
  const sent = useRef<string[]>([]);
  const walk = useRef<{ list: string[]; at: number; draft: string } | null>(null);

  // Works from other text fields too (the empty list), but not behind an open popup or drawer.
  useHotkeys(
    [["alt+X", () => !document.querySelector('[role="dialog"][aria-modal="true"]') && input.current?.focus()]],
    [],
  );

  const typed = TYPED_COMMAND_RE.exec(text);
  const query = typed ? typed[1] : "";
  const all = useMemo(() => commandList(commandContext), [commandContext]);
  const items = useMemo(() => matchCommands(all, query), [all, query]);
  const menuOpen =
    focused && (byButton || (typed !== null && !(dismissed !== null && text.startsWith(dismissed))));
  const activeIndex = Math.min(active, Math.max(items.length - 1, 0));

  const blocked = streaming || sending;
  const ready = files.filter((f) => f.status === "ready").length;
  const canSend = !blocked && !filesBusy && (text.trim().length > 0 || ready > 0) && text.length <= MAX_CHARS;

  // The caret goes after the command's words (where the post number or the request goes), or to the end.
  const caretAt = (at: number | null) =>
    requestAnimationFrame(() => {
      const el = input.current;
      if (!el) return;
      el.focus();
      const pos = at ?? el.value.length;
      el.setSelectionRange(pos, pos);
    });

  // One step back (-1) or forward through the earlier messages. False when there is nowhere to go: the arrow then only
  // moves the caret.
  const recall = (step: -1 | 1): boolean => {
    let w = walk.current;
    if (!w) {
      if (step === 1) return false;
      const list = joinPrompts(history, sent.current).filter((p) => p !== text.trim());
      w = { list, at: list.length, draft: text };
    }
    const at = w.at + step;
    if (at < 0 || at > w.list.length) return false;
    const words = at === w.list.length ? w.draft : w.list[at];
    walk.current = at === w.list.length ? null : { ...w, at };
    setText(words);
    setDismissed(TYPED_COMMAND_RE.test(words) ? words : null); // it doesn't open the commands list
    caretAt(null);
    return true;
  };

  const closeMenu = () => {
    setByButton(false);
    if (typed) setDismissed(text);
  };

  const choose = (command: Command) => {
    walk.current = null;
    setByButton(false);
    setDismissed(null);
    setActive(0);
    if (command.action) {
      if (typed) setText("");
      if (command.action === "files") pickers.current?.files();
      else if (command.action === "folder") pickers.current?.folder();
      else onNewChat();
      return;
    }
    // Opened with the button over a message: the command's words go first and the message moves to the next line.
    const words = command.text ?? "";
    const rest = typed ? "" : text.trim();
    setText(rest ? `${words}\n${rest}` : words);
    caretAt(rest ? words.length : null);
  };

  const send = async () => {
    if (!canSend) return;
    const words = text.trim();
    walk.current = null;
    setText(""); // at once: the chat shows the message already
    if (await onSend(words)) {
      if (words) sent.current.push(words);
      return;
    }
    // It couldn't be sent: back in the box, unless something new was typed there.
    setText((now) => now || words);
    if (TYPED_COMMAND_RE.test(words)) setDismissed(words);
  };

  const hint = stoppingAgent
    ? stoppingAgent === "research"
      ? "Stopping the research at its next step."
      : "Stopping the Video Agent at its next step: videos it already saved stay."
    : stoppingAfterAction
    ? "Stopping after the current step: a post being made or changed always finishes first."
    : filesBusy
      ? "Uploading the files: Send waits until they are ready."
      : "Enter to send · Shift+Enter for a new line · ↑ for your earlier messages · Alt+X to type here · It asks before it makes, sends, posts or removes something, and can't approve.";

  const placeholder = waitingForGoAhead
    ? "Press Go ahead above, or type what to do instead…"
    : waitingForAnswers
      ? "Answer above, or type your answer here…"
      : quote
        ? `What should change in paragraph ${quote.paragraph}? Or ask about it…`
        : "Ask anything, or type / for commands";

  return (
    <form
      className="ui-composer"
      onSubmit={(e) => {
        e.preventDefault();
        void send();
      }}
    >
      <div className="ui-composer-box" data-focused={focused || undefined}>
        {menuOpen && (
          <SlashMenu
            id={menuId}
            items={items}
            active={activeIndex}
            query={query}
            grouped={!query}
            onChoose={choose}
            onHover={setActive}
          />
        )}
        {quote && (
          <div className="ui-composer-quote">
            <IconQuote size={16} stroke={1.75} aria-hidden="true" />
            <div className="ui-composer-quote-text">
              <span className="ui-composer-quote-where">
                Post {quote.postId} · Version {quote.version} · Paragraph {quote.paragraph}
              </span>
              <span className="ui-composer-quote-body">{quote.text}</span>
            </div>
            <IconButton label="Remove the paragraph" onClick={onClearQuote}>
              <IconX size={14} stroke={2} aria-hidden="true" />
            </IconButton>
          </div>
        )}
        <ComposerFiles files={files} onRemove={onRemoveFile} />
        {fileNote && (
          <p className="ui-composer-note" role="status">
            <span>{fileNote}</span>
            <IconButton label="Dismiss" onClick={onDismissFileNote}>
              <IconX size={14} stroke={2} aria-hidden="true" />
            </IconButton>
          </p>
        )}
        <Textarea
          ref={merged}
          variant="unstyled"
          className="ui-composer-input"
          aria-label="Message to the Assistant"
          aria-keyshortcuts="Alt+X"
          aria-controls={menuOpen ? menuId : undefined}
          aria-expanded={menuOpen}
          aria-haspopup="listbox"
          aria-autocomplete="list"
          aria-activedescendant={menuOpen && items.length ? `${menuId}-${activeIndex}` : undefined}
          role="combobox"
          placeholder={placeholder}
          autosize
          minRows={1}
          maxRows={10}
          value={text}
          onFocus={() => setFocused(true)}
          onBlur={() => {
            setFocused(false);
            setByButton(false);
          }}
          onChange={(e) => {
            const value = e.currentTarget.value;
            setText(value);
            walk.current = null; // changed: it is their own text now, and the walk starts again from it
            setActive(0);
            if (dismissed !== null && !value.startsWith(dismissed)) setDismissed(null);
          }}
          onPaste={(e) => {
            // A pasted screenshot or copied files (not text) are added as files.
            const pasted = [...e.clipboardData.files];
            if (pasted.length && !e.clipboardData.getData("text/plain")) {
              e.preventDefault();
              onAddFiles(pasted.map((file) => ({ file, folder: null })));
            }
          }}
          onKeyDown={(e) => {
            if (e.nativeEvent.isComposing) return;
            if (menuOpen) {
              const n = items.length;
              if (e.key === "ArrowDown" && n) {
                e.preventDefault();
                setActive((activeIndex + 1) % n);
                return;
              }
              if (e.key === "ArrowUp" && n) {
                e.preventDefault();
                setActive((activeIndex - 1 + n) % n);
                return;
              }
              if (((e.key === "Enter" && !e.shiftKey) || e.key === "Tab") && n) {
                e.preventDefault();
                choose(items[activeIndex]);
                return;
              }
              if (e.key === "Escape") {
                e.preventDefault();
                closeMenu();
                return;
              }
            }
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send();
              return;
            }
            const plain = !e.shiftKey && !e.ctrlKey && !e.altKey && !e.metaKey;
            if ((e.key === "ArrowUp" || e.key === "ArrowDown") && plain) {
              const el = e.currentTarget;
              if (el.selectionStart !== el.selectionEnd) return;
              const up = e.key === "ArrowUp";
              // A long message just brought back (caret still at its end) doesn't hold the arrows up.
              const walking = walk.current !== null && el.selectionStart === el.value.length;
              if (!walking && !(up ? caretEdge(el).firstLine : walk.current && caretEdge(el).lastLine)) return;
              if (recall(up ? -1 : 1)) e.preventDefault();
            }
          }}
          error={text.length > MAX_CHARS ? `At most ${MAX_CHARS.toLocaleString()} characters.` : undefined}
        />
        <div className="ui-composer-bar">
          <AddFilesMenu onAdd={onAddFiles} pickers={pickers}>
            <IconButton label="Add files or a folder" noTooltip className="ui-composer-tool">
              <IconPlus size={18} stroke={1.75} aria-hidden="true" />
            </IconButton>
          </AddFilesMenu>
          <IconButton
            label="Commands (/)"
            className="ui-composer-tool"
            data-on={menuOpen || undefined}
            onMouseDown={(e) => e.preventDefault()}
            onClick={() => {
              if (menuOpen) {
                closeMenu();
                return;
              }
              setDismissed(null);
              setActive(0);
              if (!text.trim()) setText("/");
              else if (!typed) setByButton(true);
              input.current?.focus();
            }}
          >
            <IconSlash size={18} stroke={1.75} aria-hidden="true" />
          </IconButton>
          {streaming ? (
            <Tooltip label={stopping ? "Stopping…" : "Stop"} openDelay={400} withinPortal>
              <button
                type="button"
                className="ui-composer-send"
                data-stop
                aria-label={stopping ? "Stopping" : "Stop"}
                disabled={stopping}
                onClick={onStop}
              >
                {stopping ? <Loader size={14} color="var(--text-primary)" /> : <IconPlayerStopFilled size={14} aria-hidden="true" />}
              </button>
            </Tooltip>
          ) : (
            <Tooltip label="Send (Enter)" openDelay={400} withinPortal>
              <button type="submit" className="ui-composer-send" aria-label="Send" disabled={!canSend}>
                {sending ? <Loader size={14} color="var(--text-on-accent)" /> : <IconArrowUp size={18} stroke={2.25} aria-hidden="true" />}
              </button>
            </Tooltip>
          )}
        </div>
      </div>
      <p className="ui-composer-hint" aria-live="polite">
        {hint}
      </p>
    </form>
  );
});
