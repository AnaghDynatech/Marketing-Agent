import { useEffect, useState, type FormEvent, type ReactNode } from "react";
import { Button, Modal, NumberInput, Skeleton, TextInput } from "@mantine/core";
import { IconAdjustmentsHorizontal, IconPencil, IconPlus, IconX } from "@tabler/icons-react";
import * as api from "../../api";
import { useAuth } from "../../auth/AuthContext";
import { formatRelative } from "../../lib/format";
import { notify } from "../../lib/notify";
import { Disclosure } from "../ui/Disclosure";
import { IconButton } from "../ui/IconButton";
import { Notice } from "../ui/Notice";

export const APPLIES =
  "Applies to new posts, fresh versions and edits from now on, for everyone. Posts already written stay as they are.";

type Editing = { setting: api.ContentSetting; min: number | string; max: number | string };

function isRange(v: api.ContentSettingValue): v is api.ContentRange {
  return typeof v === "object" && v !== null && !Array.isArray(v);
}

function meta(s: api.ContentSetting): string {
  if (!s.changed) return "Default";
  const who = s.changed_by ? ` by ${s.changed_by}` : "";
  const when = s.changed_at ? ` · ${formatRelative(s.changed_at)}` : "";
  return `Changed${who}${when} · default ${s.default_text}`;
}

// The content rules at the top of the notebook (backend/app/content_rules.py): the settings every new post, fresh
// version and edit follows (each with its default and allowed range), the words we avoid, the style notes (the
// notebook's content-rule notes, passed in as children) and, folded, the rules fixed in the app. Anyone can change
// the settings and the style notes. `reloadKey`: read again when it changes (the notebook was read again).
export function ContentRules({
  reloadKey,
  children,
  onEditingChange,
}: {
  reloadKey: unknown;
  children: ReactNode;
  onEditingChange?: (editing: boolean) => void;
}) {
  const { token } = useAuth();
  const [rules, setRules] = useState(() => api.peekContentRules()?.data ?? null);
  const [error, setError] = useState<string | null>(null);
  const [reloads, setReloads] = useState(0);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [saving, setSaving] = useState(false);
  const [word, setWord] = useState("");

  useEffect(() => {
    if (!token) return;
    let gone = false;
    api
      .getContentRules(token)
      .then((r) => {
        if (!gone) {
          setRules(r);
          setError(null);
        }
      })
      .catch((e: unknown) => !gone && setError(e instanceof Error ? e.message : String(e)));
    return () => {
      gone = true;
    };
  }, [token, reloadKey, reloads]);

  useEffect(() => {
    onEditingChange?.(editing !== null);
  }, [editing, onEditingChange]);

  const run = async (work: () => Promise<api.ContentRules>, done: string, failed: string) => {
    setSaving(true);
    try {
      setRules(await work());
      notify.success({ message: done });
      return true;
    } catch (e) {
      notify.error({ title: failed, message: e instanceof Error ? e.message : String(e) });
      return false;
    } finally {
      setSaving(false);
    }
  };

  const save = async (e: FormEvent) => {
    e.preventDefault();
    if (!token || !editing) return;
    const s = editing.setting;
    const noMost = s.open_high && (editing.max === "" || editing.max === null);
    const value =
      s.kind === "range"
        ? noMost
          ? { min: Number(editing.min), no_max: true }
          : { min: Number(editing.min), max: Number(editing.max) }
        : Number(editing.min);
    if (await run(() => api.changeContentSetting(token, s.key, { value }), `${s.label} saved.`, `Couldn't save ${s.label.toLowerCase()}`)) {
      setEditing(null);
    }
  };

  const reset = async () => {
    if (!token || !editing) return;
    const s = editing.setting;
    if (await run(() => api.resetContentSetting(token, s.key), `${s.label} is back to its default.`, "Couldn't reset it")) {
      setEditing(null);
    }
  };

  const words = rules?.settings.find((s) => s.kind === "words");
  const addWord = async (e: FormEvent) => {
    e.preventDefault();
    const w = word.trim();
    if (!token || !w) return;
    if (await run(() => api.changeContentSetting(token, "avoided_words", { add: [w] }), `Added “${w}” to the words we avoid.`, "Couldn't add the word")) {
      setWord("");
    }
  };
  const removeWord = (w: string) =>
    token &&
    void run(
      () => api.changeContentSetting(token, "avoided_words", { remove: [w] }),
      `Removed “${w}” from the words we avoid.`,
      "Couldn't remove the word",
    );

  const s = editing?.setting;
  const fewest = Number(editing?.min);
  return (
    <section className="ui-notebook-group ui-rules" aria-label="Content rules" aria-busy={!rules && !error ? true : undefined}>
      <h3 className="ui-notebook-group-title">
        <span className="ui-notebook-group-icon" aria-hidden="true">
          <IconAdjustmentsHorizontal size={14} stroke={1.75} />
        </span>
        Content rules
      </h3>
      <div className="ui-rules-card">
        <p className="ui-rules-lede">Every new post, fresh version and edit follows these. Anyone can change them.</p>
        {error && (
          <Notice
            tone="error"
            action={
              <Button size="compact-sm" variant="default" onClick={() => setReloads((n) => n + 1)}>
                Retry
              </Button>
            }
          >
            Couldn't load the content rules: {error}
          </Notice>
        )}
        {rules && !rules.can_save && (
          <Notice tone="warning">The settings can't be changed yet: their table hasn't been created. Posts use the defaults.</Notice>
        )}
        <ul className="ui-rules-settings">
          {!rules && !error &&
            [0, 1, 2, 3].map((i) => (
              <li key={i} className="ui-rule">
                <Skeleton height={36} radius={8} />
              </li>
            ))}
          {rules?.settings
            .filter((x) => x.kind !== "words")
            .map((x) => (
              <li key={x.key} className="ui-rule" data-changed={x.changed || undefined}>
                <div className="ui-rule-text">
                  <span className="ui-rule-label">{x.label}</span>
                  <span className="ui-rule-meta">{meta(x)}</span>
                </div>
                <span className="ui-rule-value">{x.value_text}</span>
                <IconButton
                  label={`Change ${x.label.toLowerCase()}`}
                  className="ui-rule-edit"
                  disabled={!rules.can_save}
                  onClick={() =>
                    setEditing({
                      setting: x,
                      min: isRange(x.value) ? x.value.min : (x.value as number),
                      max: isRange(x.value) ? (x.value.max ?? "") : 0,
                    })
                  }
                >
                  <IconPencil size={16} stroke={1.75} aria-hidden="true" />
                </IconButton>
              </li>
            ))}
        </ul>

        {words && (
          <div className="ui-rules-words">
            <div className="ui-rules-sub-head">
              <span className="ui-rule-label">{words.label}</span>
              <span className="ui-rule-meta">{meta(words)}</span>
            </div>
            <ul className="ui-rules-chips" aria-label={words.label}>
              {(words.value as string[]).map((w) => (
                <li key={w} className="ui-rule-word">
                  <span>{w}</span>
                  <button
                    type="button"
                    className="ui-rule-word-remove"
                    aria-label={`Remove “${w}”`}
                    disabled={saving || !rules?.can_save}
                    onClick={() => removeWord(w)}
                  >
                    <IconX size={12} stroke={2} aria-hidden="true" />
                  </button>
                </li>
              ))}
              {(words.value as string[]).length === 0 && <li className="ui-rule-meta">None: any word may be used.</li>}
            </ul>
            <form className="ui-rules-add" onSubmit={(e) => void addWord(e)}>
              <TextInput
                size="xs"
                aria-label="A word or phrase to avoid"
                placeholder="Add a word or phrase"
                value={word}
                maxLength={60}
                disabled={!rules?.can_save}
                onChange={(e) => setWord(e.currentTarget.value)}
              />
              <Button
                type="submit"
                size="compact-sm"
                variant="default"
                leftSection={<IconPlus size={14} stroke={1.75} aria-hidden="true" />}
                disabled={!word.trim() || !rules?.can_save}
                loading={saving && word.trim() !== ""}
              >
                Add
              </Button>
            </form>
          </div>
        )}

        {children}

        {rules && (
          <Disclosure title="Fixed in the app" meta={String(rules.fixed.length)}>
            <ul className="ui-rules-fixed">
              {rules.fixed.map((f) => (
                <li key={f.title}>
                  <strong>{f.title}.</strong> {f.text}
                </li>
              ))}
            </ul>
            <p className="ui-rule-meta">These keep posts safe and fitting the page, so they can't be changed by talking. A developer can change them.</p>
          </Disclosure>
        )}
      </div>

      <Modal
        opened={editing !== null}
        onClose={() => !saving && setEditing(null)}
        title={s ? `Change ${s.label.toLowerCase()}` : ""}
        size={440}
        centered
      >
        {editing && s && (
          <form className="ui-note-form" onSubmit={(e) => void save(e)}>
            <p className="ui-dialog-lede">{s.help}</p>
            {s.kind === "range" ? (
              <div className="ui-rules-range">
                <NumberInput
                  label="Fewest"
                  min={s.low}
                  max={s.min_high}
                  allowDecimal={false}
                  clampBehavior="blur"
                  value={editing.min}
                  onChange={(v) => setEditing({ ...editing, min: v })}
                  suffix={` ${s.unit}`}
                  data-autofocus
                />
                <NumberInput
                  label="Most"
                  placeholder={s.open_high ? "No limit" : undefined}
                  min={Number.isFinite(fewest) ? fewest + s.gap : s.low}
                  max={s.high}
                  allowDecimal={false}
                  clampBehavior="blur"
                  value={editing.max}
                  onChange={(v) => setEditing({ ...editing, max: v })}
                  suffix={` ${s.unit}`}
                />
              </div>
            ) : (
              <NumberInput
                label={s.label}
                min={s.low}
                max={s.high}
                allowDecimal={false}
                clampBehavior="blur"
                value={editing.min}
                onChange={(v) => setEditing({ ...editing, min: v })}
                suffix={` ${s.unit}`}
                data-autofocus
              />
            )}
            <p className="ui-note-form-hint">
              Allowed: {s.allowed}. Default: {s.default_text}.{s.open_high && " Leave Most empty for no limit."}
            </p>
            <Notice tone="info">{APPLIES}</Notice>
            <div className="ui-confirm-footer">
              {s.changed && (
                <Button variant="subtle" className="ui-rules-reset" onClick={() => void reset()} disabled={saving}>
                  Reset to default
                </Button>
              )}
              <Button variant="default" onClick={() => setEditing(null)} disabled={saving}>
                Cancel
              </Button>
              <Button type="submit" loading={saving}>
                Save
              </Button>
            </div>
          </form>
        )}
      </Modal>
    </section>
  );
}
