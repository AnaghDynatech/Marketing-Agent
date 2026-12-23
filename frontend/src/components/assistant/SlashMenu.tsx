import { Fragment, useEffect, useRef } from "react";
import type { Command } from "./commands";

interface Section {
  group: string | null;
  entries: { command: Command; index: number }[];
}

// The list of "/" commands above the message box, as in Claude: filtered by what is typed after "/", grouped while
// nothing is typed. The keys stay in the message box (↑ ↓ move, Enter or Tab choose, Esc closes), so this is a
// listbox the box points at with aria-activedescendant; a click chooses without taking the focus away.
export function SlashMenu({
  id,
  items,
  active,
  query,
  grouped,
  onChoose,
  onHover,
}: {
  id: string;
  items: Command[];
  active: number;
  query: string;
  /** Group headings (nothing typed yet). */
  grouped: boolean;
  onChoose: (command: Command) => void;
  onHover: (index: number) => void;
}) {
  const list = useRef<HTMLDivElement>(null);

  // Keep the active command in view while ↑ ↓ move through a long list.
  useEffect(() => {
    list.current?.querySelector<HTMLElement>(`[data-index="${active}"]`)?.scrollIntoView({ block: "nearest" });
  }, [active, items]);

  const sections: Section[] = [];
  items.forEach((command, index) => {
    const group = grouped ? command.group : null;
    const last = sections[sections.length - 1];
    if (last && last.group === group) last.entries.push({ command, index });
    else sections.push({ group, entries: [{ command, index }] });
  });

  const option = ({ command: c, index: i }: Section["entries"][number]) => (
    <div
      key={c.name}
      id={`${id}-${i}`}
      role="option"
      aria-selected={i === active}
      data-index={i}
      data-active={i === active || undefined}
      className="ui-slash-item"
      onMouseDown={(e) => e.preventDefault()}
      onMouseMove={() => {
        if (i !== active) onHover(i);
      }}
      onClick={() => onChoose(c)}
    >
      <span className="ui-slash-icon" aria-hidden="true">
        <c.icon size={16} stroke={1.75} />
      </span>
      <span className="ui-slash-name">/{c.name}</span>
      <span className="ui-slash-text">
        <span className="ui-slash-title">{c.title}</span>
        {c.hint && <span className="ui-slash-hint">{c.hint}</span>}
      </span>
    </div>
  );

  return (
    <div className="ui-slash">
      <div ref={list} id={id} className="ui-slash-list" role="listbox" aria-label="Commands">
        {items.length === 0 && (
          <p className="ui-slash-empty" role="presentation">
            No command matches “/{query}”. Press Enter to send it as a message, or Esc to close this list.
          </p>
        )}
        {sections.map((s, si) =>
          s.group ? (
            <div key={s.group} role="group" aria-labelledby={`${id}-g${si}`} className="ui-slash-section">
              <div id={`${id}-g${si}`} role="presentation" className="ui-slash-group">
                {s.group}
              </div>
              {s.entries.map(option)}
            </div>
          ) : (
            <Fragment key={`all-${si}`}>{s.entries.map(option)}</Fragment>
          ),
        )}
      </div>
      <p className="ui-slash-keys" aria-hidden="true">
        <kbd>↑</kbd>
        <kbd>↓</kbd> to move · <kbd>Enter</kbd> to choose · <kbd>Esc</kbd> to close
      </p>
    </div>
  );
}
