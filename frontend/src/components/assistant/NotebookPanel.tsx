import { useState } from "react";
import { Button, Menu, Modal, Select, Skeleton, Switch, TextInput, Textarea } from "@mantine/core";
import {
  IconArchive,
  IconArrowBackUp,
  IconCheck,
  IconDots,
  IconNotebook,
  IconPencil,
  IconPlus,
} from "@tabler/icons-react";
import * as api from "../../api";
import { useAuth } from "../../auth/AuthContext";
import { formatRelative } from "../../lib/format";
import { notify } from "../../lib/notify";
import { ConfirmDialog } from "../ui/ConfirmDialog";
import { EmptyPanel } from "../ui/EmptyPanel";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";
import { StatusChip } from "../ui/StatusChip";
import { Chip } from "../ui/Chip";

const NOTE_KINDS: { value: api.AssistantNoteKind; label: string; plural: string; hint: string }[] = [
  { value: "rule", label: "Rule", plural: "Rules", hint: "Something every post must or must not do" },
  { value: "preference", label: "Preference", plural: "Preferences", hint: "How Marketing likes things written" },
  { value: "decision", label: "Decision", plural: "Decisions", hint: "Something Marketing decided" },
  { value: "fact", label: "Fact", plural: "Facts", hint: "A company fact the data doesn't hold" },
  { value: "glossary", label: "Name or term", plural: "Names and terms", hint: "The right name or spelling of something" },
  { value: "open_question", label: "Open question", plural: "Open questions", hint: "Something still to find out" },
];

function whoSaved(note: api.AssistantNote): string {
  const who = note.by_user_name ?? "someone";
  const by = note.created_by === "assistant" ? `Saved by the Assistant in ${who}'s chat` : `Added by ${who}`;
  const changed = note.updated_by_name ? ` · changed by ${note.updated_by_name}` : "";
  return `${by} · ${formatRelative(note.created_at)}${changed}`;
}

type Draft = { id: number | null; kind: api.AssistantNoteKind; title: string; content: string };

// The Assistant's notebook: Marketing's lasting rules, preferences, decisions, facts, names and open questions,
// shared by every chat. Anyone can add a note; a Marketing Head, Director or Admin can edit, resolve or archive one.
export function NotebookPanel({
  notebook,
  error,
  showArchived,
  onShowArchived,
  onRetry,
  onChanged,
}: {
  notebook: api.AssistantNotebook | null;
  error: string | null;
  showArchived: boolean;
  onShowArchived: (show: boolean) => void;
  onRetry: () => void;
  onChanged: () => void;
}) {
  const { token } = useAuth();
  const [draft, setDraft] = useState<Draft | null>(null);
  const [saving, setSaving] = useState(false);
  const [archiving, setArchiving] = useState<api.AssistantNote | null>(null);

  const notes = notebook?.notes ?? [];
  const canEdit = notebook?.can_edit ?? false;
  const live = notes.filter((n) => n.status !== "archived");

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

  const groups = NOTE_KINDS.map((k) => ({ ...k, notes: notes.filter((n) => n.kind === k.value) })).filter(
    (g) => g.notes.length > 0,
  );

  return (
    <aside className="ui-notebook" aria-labelledby="notebook-title" aria-busy={!notebook && !error ? true : undefined}>
      <div className="ui-notebook-head">
        <div>
          <h2 className="ui-notebook-title" id="notebook-title">
            Notebook {notebook && <Chip>{live.length}</Chip>}
          </h2>
          <p className="ui-notebook-caption">What every chat follows. The Assistant adds notes when you tell it a rule.</p>
        </div>
        <Button
          className="ui-notebook-add"
          size="sm"
          variant="default"
          leftSection={<IconPlus size={16} stroke={1.75} aria-hidden="true" />}
          onClick={() => setDraft({ id: null, kind: "rule", title: "", content: "" })}
        >
          Add note
        </Button>
      </div>

      {canEdit && (
        <Switch
          className="ui-notebook-switch"
          size="sm"
          label="Show archived notes"
          checked={showArchived}
          onChange={(e) => onShowArchived(e.currentTarget.checked)}
        />
      )}

      {error && (
        <Notice tone="error" action={<Button size="compact-sm" variant="default" onClick={onRetry}>Retry</Button>}>
          {error}
        </Notice>
      )}
      {!notebook && !error && (
        <div className="ui-notebook-groups">
          {[0, 1].map((i) => (
            <Skeleton key={i} height={84} radius={12} />
          ))}
        </div>
      )}
      {notebook && notes.length === 0 && (
        <EmptyPanel
          compact
          icon={IconNotebook}
          title="Nothing saved yet"
          description="Tell the Assistant a rule (“never mention AWS or Google”), or add a note here."
        />
      )}
      {groups.length > 0 && (
        <div className="ui-notebook-groups">
          {groups.map((g) => (
            <section key={g.value} className="ui-notebook-group" aria-label={g.plural}>
              <h3 className="ui-notebook-group-title">
                {g.plural} <span className="ui-notebook-group-count">{g.notes.length}</span>
              </h3>
              <ul className="ui-notebook-notes">
                {g.notes.map((note) => (
                  <li key={note.id} className="ui-note" data-archived={note.status === "archived" || undefined}>
                    <div className="ui-note-head">
                      <span className="ui-note-title">{note.title}</span>
                      {note.status === "open" && <StatusChip tone="warning" label="Open" withIcon={false} />}
                      {note.status === "resolved" && <StatusChip tone="success" label="Resolved" withIcon={false} />}
                      {note.status === "archived" && <StatusChip tone="neutral" label="Archived" withIcon={false} />}
                      {canEdit && (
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
                    <p className="ui-note-content">{note.content}</p>
                    <p className="ui-note-meta">{whoSaved(note)}</p>
                  </li>
                ))}
              </ul>
            </section>
          ))}
        </div>
      )}
      {notebook && !canEdit && (
        <p className="ui-notebook-foot">Only a Marketing Head, Director or Admin can change or archive notes.</p>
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
            />
            <TextInput
              label="Title"
              placeholder="e.g. No competitor platforms"
              value={draft.title}
              maxLength={300}
              required
              onChange={(e) => {
                const title = e.currentTarget.value;
                setDraft((d) => (d ? { ...d, title } : d));
              }}
              data-autofocus
            />
            <Textarea
              label="Note"
              placeholder="e.g. Never mention AWS or Google in posts."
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
              Every chat sees the notebook. Changes are listed in the Activity log.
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
    </aside>
  );
}
