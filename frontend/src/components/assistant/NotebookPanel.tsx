import { useEffect, useState } from "react";
import { Button, Menu, Modal, SegmentedControl, Select, Skeleton, TextInput, Textarea } from "@mantine/core";
import {
  IconArchive,
  IconArrowBackUp,
  IconBook2,
  IconCheck,
  IconDots,
  IconGavel,
  IconHeart,
  IconHelpCircle,
  IconInfoCircle,
  IconLayoutList,
  IconNotebook,
  IconPencil,
  IconPlus,
  IconSignature,
  IconWriting,
  type Icon,
} from "@tabler/icons-react";
import * as api from "../../api";
import { useAuth } from "../../auth/AuthContext";
import { formatRelative } from "../../lib/format";
import { notify } from "../../lib/notify";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyPanel } from "../ui/EmptyPanel";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { SearchField } from "../ui/SearchField";
import { StatusChip } from "../ui/StatusChip";
import { ContentRules } from "./ContentRules";

const NOTE_KINDS: { value: api.AssistantNoteKind; label: string; plural: string; hint: string; icon: Icon }[] = [
  { value: "rule", label: "Rule", plural: "Rules", hint: "Something every post must or must not do", icon: IconGavel },
  { value: "preference", label: "Preference", plural: "Preferences", hint: "How Marketing likes things written", icon: IconHeart },
  { value: "decision", label: "Decision", plural: "Decisions", hint: "Something Marketing decided", icon: IconSignature },
  { value: "fact", label: "Fact", plural: "Facts", hint: "A company fact the data doesn't hold", icon: IconInfoCircle },
  { value: "glossary", label: "Name or term", plural: "Names and terms", hint: "The right name or spelling of something", icon: IconBook2 },
  { value: "open_question", label: "Open question", plural: "Open questions", hint: "Something still to find out", icon: IconHelpCircle },
  {
    value: "content_angle",
    label: "Content angle",
    plural: "Content angles",
    hint: "A way Marketing builds a one-pager's page: Use when, Pull from the sources, Title style, Introduction, Section 1, Section 2 and an Example. The Content Agent picks one for each new post from the topic's sources; anyone can change it.",
    icon: IconLayoutList,
  },
  {
    value: "content_rule",
    label: "Content rule",
    plural: "Style notes",
    hint: "How posts read (tone, wording, first lines, closings). Every new post and edit follows it; anyone can change it.",
    icon: IconWriting,
  },
];

// Content rules (backend/content_agent/rules.py): at most this many live, and a warning above this many characters.
const STYLE_NOTES_MAX = 20;
const STYLE_NOTES_LONG_CHARS = 3000;

// A content angle's title is saved on each version it shapes (backend/content_agent/page_angles.py).
const ANGLE_TITLE_MAX = 30;

// Anyone signed in can change or archive these kinds; other notes need a Marketing Head, Director or Admin.
const OPEN_KINDS: ReadonlySet<api.AssistantNoteKind> = new Set(["content_rule", "content_angle"]);

// A note longer than this, or with more lines, is cut to 3 lines with Show more.
const LONG_NOTE_CHARS = 160;

function whoSaved(note: api.AssistantNote): string {
  const who = note.by_user_name ?? "someone";
  const by = note.created_by === "assistant" ? `Saved by the Assistant in ${who}'s chat` : `Added by ${who}`;
  const changed = note.updated_by_name ? ` · changed by ${note.updated_by_name}` : "";
  return `${by} · ${formatRelative(note.created_at)}${changed}`;
}

function matches(note: api.AssistantNote, query: string): boolean {
  const q = query.trim().toLowerCase();
  return !q || note.title.toLowerCase().includes(q) || note.content.toLowerCase().includes(q);
}

type Draft = { id: number | null; kind: api.AssistantNoteKind; title: string; content: string };

function NoteContent({ text }: { text: string }) {
  const [open, setOpen] = useState(false);
  const long = text.length > LONG_NOTE_CHARS || text.split("\n").length > 3;
  return (
    <>
      <p className="ui-note-content" data-clamped={long && !open ? true : undefined}>
        {text}
      </p>
      {long && (
        <button type="button" className="ui-note-more" aria-expanded={open} onClick={() => setOpen((x) => !x)}>
          {open ? "Show less" : "Show more"}
        </button>
      )}
    </>
  );
}

// The Assistant's notebook, in the work panel: Marketing's lasting rules, preferences, decisions, facts, names and
// open questions, shared by every chat. Anyone can add a note; a Marketing Head, Director or Admin can edit, resolve
// or archive one. Notes the Assistant saved during this reply are marked New.
export function NotebookPanel({
  notebook,
  error,
  showArchived,
  onShowArchived,
  onRetry,
  onChanged,
  newIds,
  onEditingChange,
}: {
  notebook: api.AssistantNotebook | null;
  error: string | null;
  showArchived: boolean;
  onShowArchived: (show: boolean) => void;
  onRetry: () => void;
  onChanged: () => void;
  /** Notes saved or changed during the reply on screen. */
  newIds?: ReadonlySet<number>;
  /** Says when the note form opens and closes (the panel doesn't switch tabs under it). */
  onEditingChange?: (editing: boolean) => void;
}) {
  const { token } = useAuth();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [archiving, setArchiving] = useState<api.AssistantNote | null>(null);
  const [query, setQuery] = useState("");
  const [rulesEditing, setRulesEditing] = useState(false);

  const editing = draft !== null || archiving !== null || rulesEditing;
  useEffect(() => {
    onEditingChange?.(editing);
  }, [editing, onEditingChange]);

  const notes = notebook?.notes ?? [];
  const canEdit = notebook?.can_edit ?? false;
  const live = notes.filter((n) => n.status !== "archived");
  const shown = notes.filter((n) => matches(n, query));

  const save = async () => {
    if (!token || !draft) return;
    setSaving(true);
    try {
      const body = { kind: draft.kind, title: draft.title.trim(), content: draft.content.trim() };
      if (draft.id === null) await api.createAssistantNote(token, body);
      else await api.updateAssistantNote(token, draft.id, body);
      notify.success({ message: draft.id === null ? "Note added to the notebook." : "Note saved." });
      setDraft(null);
      onChanged();
    } catch (e) {
      notify.error({ title: "Couldn't save the note", message: e instanceof Error ? e.message : String(e) });
    } finally {
      setSaving(false);
    }
  };

  const setStatus = async (note: api.AssistantNote, status: api.AssistantNoteStatus, done: string) => {
    if (!token) return;
    setSaving(true);
    try {
      await api.updateAssistantNote(token, note.id, { status });
      notify.success({ message: done });
      setArchiving(null);
      onChanged();
    } catch (e) {
      notify.error({ title: "Couldn't change the note", message: e instanceof Error ? e.message : String(e) });
    } finally {
      setSaving(false);
    }
  };

  const canEditNote = (note: api.AssistantNote) => canEdit || OPEN_KINDS.has(note.kind);

  const renderNote = (note: api.AssistantNote) => (
      <li
        key={note.id}
        className="ui-note"
        data-archived={note.status === "archived" || undefined}
        data-new={newIds?.has(note.id) || undefined}
      >
        <div className="ui-note-head">
          <span className="ui-note-title">{note.title}</span>
          {newIds?.has(note.id) && <StatusChip tone="info" label="New" withIcon={false} />}
          {note.status === "open" && <StatusChip tone="warning" label="Open" withIcon={false} />}
          {note.status === "resolved" && <StatusChip tone="success" label="Resolved" withIcon={false} />}
          {note.status === "archived" && <StatusChip tone="neutral" label="Archived" withIcon={false} />}
          {canEditNote(note) && (
            <Menu position="bottom-end" width={200}>
              <Menu.Target>
                <IconButton label={`More for note “${note.title}”`} noTooltip className="ui-note-menu">
                  <IconDots size={16} stroke={1.75} aria-hidden="true" />
                </IconButton>
              </Menu.Target>
              <Menu.Dropdown>
                <Menu.Item
                  leftSection={<IconPencil size={16} stroke={1.75} aria-hidden="true" />}
                  onClick={() => setDraft({ id: note.id, kind: note.kind, title: note.title, content: note.content })}
                >
                  Edit
                </Menu.Item>
                {note.status === "open" && (
                  <Menu.Item
                    leftSection={<IconCheck size={16} stroke={1.75} aria-hidden="true" />}
                    onClick={() => void setStatus(note, "resolved", "Marked as resolved.")}
                  >
                    Mark resolved
                  </Menu.Item>
                )}
                {note.status === "archived" ? (
                  <Menu.Item
                    leftSection={<IconArrowBackUp size={16} stroke={1.75} aria-hidden="true" />}
                    onClick={() =>
                      void setStatus(note, note.kind === "open_question" ? "open" : "active", "Note restored.")
                    }
                  >
                    Restore
                  </Menu.Item>
                ) : (
                  <Menu.Item
                    data-danger
                    leftSection={<IconArchive size={16} stroke={1.75} aria-hidden="true" />}
                    onClick={() => setArchiving(note)}
                  >
                    Archive
                  </Menu.Item>
                )}
              </Menu.Dropdown>
            </Menu>
          )}
        </div>
        <NoteContent text={note.content} />
        <p className="ui-note-meta">{whoSaved(note)}</p>
      </li>
  );

  // Content rules are shown with the content settings, at the top.
  const groups = NOTE_KINDS.filter((k) => k.value !== "content_rule")
    .map((k) => ({ ...k, notes: shown.filter((n) => n.kind === k.value) }))
    .filter((g) => g.notes.length > 0);
  const styleNotes = shown.filter((n) => n.kind === "content_rule");
  const liveStyleNotes = live.filter((n) => n.kind === "content_rule");
  const styleChars = liveStyleNotes.reduce((sum, n) => sum + n.title.length + n.content.length, 0);

  return (
    <div className="ui-notebook" aria-busy={!notebook && !error ? true : undefined}>
      <div className="ui-notebook-toolbar">
        <div className="ui-notebook-search">
          <SearchField value={query} onChange={setQuery} placeholder="Search notes" />
        </div>
        <Button
          size="sm"
          variant="default"
          leftSection={<IconPlus size={16} stroke={1.75} aria-hidden="true" />}
          onClick={() => setDraft({ id: null, kind: "rule", title: "", content: "" })}
        >
          Add note
        </Button>
      </div>
      <div className="ui-notebook-bar">
        <p className="ui-notebook-caption">
          {notebook ? `${live.length} ${live.length === 1 ? "note" : "notes"} that` : "Notes that"} every chat
          follows, shared by everyone.
        </p>
        {canEdit && (
          <SegmentedControl
            size="xs"
            aria-label="Which notes"
            value={showArchived ? "all" : "live"}
            onChange={(v) => onShowArchived(v === "all")}
            data={[
              { value: "live", label: "In use" },
              { value: "all", label: "With archived" },
            ]}
          />
        )}
      </div>

      {error && (
        <Notice tone="error" action={<Button size="compact-sm" variant="default" onClick={onRetry}>Retry</Button>}>
          {error}
        </Notice>
      )}
      {!notebook && !error && (
        <div className="ui-notebook-groups">
          {[0, 1, 2].map((i) => (
            <Skeleton key={i} height={84} radius={12} />
          ))}
        </div>
      )}
      {notebook && (
        <ContentRules reloadKey={notebook} onEditingChange={setRulesEditing}>
          <div className="ui-rules-notes">
            <div className="ui-rules-sub-head">
              <span className="ui-rule-label">Style notes</span>
              <span className="ui-rule-meta">
                {liveStyleNotes.length} of {STYLE_NOTES_MAX}
              </span>
              <Button
                size="compact-sm"
                variant="subtle"
                className="ui-rules-add-note"
                leftSection={<IconPlus size={14} stroke={1.75} aria-hidden="true" />}
                disabled={liveStyleNotes.length >= STYLE_NOTES_MAX}
                onClick={() => setDraft({ id: null, kind: "content_rule", title: "", content: "" })}
              >
                Add style note
              </Button>
            </div>
            {styleChars > STYLE_NOTES_LONG_CHARS && (
              <Notice tone="warning">
                The style notes are getting long. Every one goes into every post, so keep them short and archive the ones
                that no longer apply.
              </Notice>
            )}
            {styleNotes.length > 0 ? (
              <ul className="ui-notebook-notes">{styleNotes.map(renderNote)}</ul>
            ) : (
              <p className="ui-rule-meta">
                {query.trim()
                  ? "No style notes match."
                  : "None yet. Tell the Assistant how posts should read, such as “never open a caption with a question”."}
              </p>
            )}
          </div>
        </ContentRules>
      )}
      {notebook && notes.length === 0 && (
        <EmptyPanel
          compact
          icon={IconNotebook}
          title="Nothing saved yet"
          description="Tell the Assistant a rule in any chat, such as “never mention AWS or Google”, and it saves it here. Or add a note yourself."
        />
      )}
      {notebook && notes.length > 0 && shown.length === 0 && (
        <p className="ui-notebook-none" role="status">
          No notes match “{query.trim()}”.
        </p>
      )}
      {groups.length > 0 && (
        <div className="ui-notebook-groups">
          {groups.map((g) => {
            const KindIcon = g.icon;
            return (
              <section key={g.value} className="ui-notebook-group" aria-label={g.plural}>
                <h3 className="ui-notebook-group-title">
                  <span className="ui-notebook-group-icon" aria-hidden="true">
                    <KindIcon size={14} stroke={1.75} />
                  </span>
                  {g.plural}
                  <span className="ui-notebook-group-count">{g.notes.length}</span>
                </h3>
                <ul className="ui-notebook-notes">
                  {g.notes.map(renderNote)}
                </ul>
              </section>
            );
          })}
        </div>
      )}
      {notebook && !canEdit && (
        <p className="ui-notebook-foot">
          Only a Marketing Head, Director or Admin can change or archive notes. Anyone can change the content rules and
          content angles.
        </p>
      )}

      <Modal
        opened={draft !== null}
        onClose={() => !saving && setDraft(null)}
        title={draft?.id === null ? "Add a note" : "Edit the note"}
        size={520}
        centered
      >
        {draft && (
          <form
            className="ui-note-form"
            onSubmit={(e) => {
              e.preventDefault();
              void save();
            }}
          >
            <Select
              label="Kind"
              data={NOTE_KINDS.map((k) => ({ value: k.value, label: k.label }))}
              value={draft.kind}
              onChange={(v) => v && setDraft({ ...draft, kind: v as api.AssistantNoteKind })}
              description={NOTE_KINDS.find((k) => k.value === draft.kind)?.hint}
              allowDeselect={false}
              // Only a Marketing Head, Director or Admin can turn a content rule or angle into another kind of note.
              disabled={draft.id !== null && !canEdit}
            />
            <TextInput
              label="Title"
              placeholder={draft.kind === "content_angle" ? "e.g. Problem to fix" : "e.g. No competitor platforms"}
              description={
                draft.kind === "content_angle"
                  ? `At most ${ANGLE_TITLE_MAX} characters; each version shows it.`
                  : undefined
              }
              value={draft.title}
              maxLength={draft.kind === "content_angle" ? ANGLE_TITLE_MAX : 300}
              required
              onChange={(e) => {
                const title = e.currentTarget.value;
                setDraft((d) => (d ? { ...d, title } : d));
              }}
              data-autofocus
            />
            <Textarea
              label="Note"
              placeholder={
                draft.kind === "content_angle"
                  ? "Use when: …\nPull from the sources: …\nTitle style: …\nSection 1: …\nSection 2: …\nExample: …"
                  : "e.g. Never mention AWS or Google in posts."
              }
              value={draft.content}
              maxLength={4000}
              required
              autosize
              minRows={3}
              maxRows={10}
              onChange={(e) => {
                const content = e.currentTarget.value;
                setDraft((d) => (d ? { ...d, content } : d));
              }}
            />
            <p className="ui-note-form-hint">
              {draft.kind === "content_rule"
                ? "The Content and Edit Agents follow it in every new post, fresh version and edit. Changes are listed in the Activity log."
                : draft.kind === "content_angle"
                  ? "The Content Agent reads it when it picks the angle for a new post or fresh version. Changes are listed in the Activity log."
                  : "Every chat sees the notebook. Changes are listed in the Activity log."}
            </p>
            <div className="ui-confirm-footer">
              <Button variant="default" onClick={() => setDraft(null)} disabled={saving}>
                Cancel
              </Button>
              <Button type="submit" loading={saving} disabled={!draft.title.trim() || !draft.content.trim()}>
                {draft.id === null ? "Add note" : "Save"}
              </Button>
            </div>
          </form>
        )}
      </Modal>

      <ConfirmDialog
        opened={archiving !== null}
        title="Archive this note?"
        confirmLabel="Archive"
        danger
        loading={saving}
        onClose={() => setArchiving(null)}
        onConfirm={() => archiving && void setStatus(archiving, "archived", "Note archived.")}
      >
        The Assistant will stop following “{archiving?.title}”. You can restore it from the archived notes.
      </ConfirmDialog>
    </div>
  );
}
