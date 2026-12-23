import { useRef, type ReactNode } from "react";
import { Tabs } from "@mantine/core";
import { IconBulb, IconFileText, IconNotebook, IconPaperclip, IconX, type Icon } from "@tabler/icons-react";
import { IconButton } from "../ui/IconButton";

export type PanelTab = "post" | "topic" | "files" | "notebook";

const TABS: { value: PanelTab; label: string; icon: Icon }[] = [
  { value: "post", label: "Post", icon: IconFileText },
  { value: "topic", label: "Topic", icon: IconBulb },
  { value: "files", label: "Files", icon: IconPaperclip },
  { value: "notebook", label: "Notebook", icon: IconNotebook },
];

const KEY_STEP = 24; // px per arrow key on the drag handle

// The panel beside the chat (in a drawer on narrow screens): the post and the topic the chat is working on, the files
// added to it, and the notebook. Beside the chat its width is set with the drag handle on its left edge (or the arrow keys on it).
export function WorkPanel({
  tab,
  onTab,
  counts,
  post,
  topic,
  files,
  notebook,
  onClose,
  resize,
}: {
  tab: PanelTab;
  onTab: (tab: PanelTab) => void;
  /** Shown beside a tab's name (the chat's files, the notebook's notes). */
  counts?: Partial<Record<PanelTab, number>>;
  post: ReactNode;
  topic: ReactNode;
  files: ReactNode;
  notebook: ReactNode;
  /** Beside the chat: closes the panel (a drawer has its own close button). */
  onClose?: () => void;
  /** Beside the chat: the width and its limits, and what to call when the handle moves. */
  resize?: { width: number; min: number; max: number; onWidth: (width: number) => void };
}) {
  const drag = useRef<{ x: number; width: number } | null>(null);
  const content: Record<PanelTab, ReactNode> = { post, topic, files, notebook };

  return (
    <aside className="ui-workpanel" aria-label="Work panel" data-beside={resize ? true : undefined}>
      {resize && (
        <div
          className="ui-workpanel-handle"
          role="separator"
          aria-orientation="vertical"
          aria-label="Panel width"
          aria-valuemin={resize.min}
          aria-valuemax={resize.max}
          aria-valuenow={Math.round(resize.width)}
          tabIndex={0}
          onPointerDown={(e) => {
            e.currentTarget.setPointerCapture(e.pointerId);
            drag.current = { x: e.clientX, width: resize.width };
          }}
          onPointerMove={(e) => {
            if (!drag.current) return;
            // The panel is on the right: dragging left makes it wider.
            resize.onWidth(drag.current.width + drag.current.x - e.clientX);
          }}
          onPointerUp={() => {
            drag.current = null;
          }}
          onPointerCancel={() => {
            drag.current = null;
          }}
          onKeyDown={(e) => {
            if (e.key === "ArrowLeft") resize.onWidth(resize.width + KEY_STEP);
            else if (e.key === "ArrowRight") resize.onWidth(resize.width - KEY_STEP);
            else if (e.key === "Home") resize.onWidth(resize.max);
            else if (e.key === "End") resize.onWidth(resize.min);
            else return;
            e.preventDefault();
          }}
        />
      )}
      <Tabs value={tab} onChange={(v) => v && onTab(v as PanelTab)} className="ui-workpanel-tabs">
        <div className="ui-workpanel-head">
          <Tabs.List className="ui-workpanel-tablist">
            {TABS.map((t) => {
              const TabIcon = t.icon;
              const count = counts?.[t.value];
              return (
                <Tabs.Tab key={t.value} value={t.value} leftSection={<TabIcon size={16} stroke={1.75} aria-hidden="true" />}>
                  {t.label}
                  {count !== undefined && <span className="ui-workpanel-count">{count}</span>}
                </Tabs.Tab>
              );
            })}
          </Tabs.List>
          {onClose && (
            <IconButton label="Close the panel" onClick={onClose} className="ui-workpanel-close">
              <IconX size={18} stroke={1.75} aria-hidden="true" />
            </IconButton>
          )}
        </div>
        {TABS.map((t) => (
          <Tabs.Panel key={t.value} value={t.value} className="ui-workpanel-body">
            {content[t.value]}
          </Tabs.Panel>
        ))}
      </Tabs>
    </aside>
  );
}
