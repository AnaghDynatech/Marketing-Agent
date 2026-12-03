import type { ReactNode } from "react";
import { Button, Modal, Switch, Tooltip } from "@mantine/core";
import {
  IconArrowBackUp,
  IconArrowForwardUp,
  IconCheck,
  IconColumns2,
  IconKeyboard,
  IconMinus,
  IconPlus,
  IconX,
  type Icon,
} from "@tabler/icons-react";
import { IconButton } from "../ui/IconButton";
import { StatusChip } from "../ui/StatusChip";

// Shared frame of the canvas edit window: top bar, tool rail, panel tabs, bottom bar,
// shortcuts dialog and the zoom/fit maths. Both editors (AI edit, Layers) build on it.

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="ui-kbd">{children}</kbd>;
}

// ---- Top bar ----
export interface TopBarProps {
  meta: string;
  unsaved: number;
  canUndo: boolean;
  canRedo: boolean;
  onUndo: () => void;
  onRedo: () => void;
  compare: boolean;
  onCompareToggle: () => void;
  compareDisabled?: boolean;
  onDiscard: () => void;
  onSave: () => void;
  saveDisabled: boolean;
  saving?: boolean;
  saveLabel?: string;
  onClose: () => void;
}

export function CanvasTopBar(p: TopBarProps) {
  return (
    <header className="ui-cv-top">
      <div className="ui-cv-top-left">
        <IconButton label="Close window" onClick={p.onClose}>
          <IconX size={20} stroke={1.75} aria-hidden="true" />
        </IconButton>
        <span className="ui-cv-top-sep" aria-hidden="true" />
        <div className="ui-cv-title-block">
          <div className="ui-cv-title-row">
            <h1 className="ui-cv-title">Edit image</h1>
            {p.unsaved > 0 && (
              <StatusChip tone="warning" withIcon={false} label={`${p.unsaved} unsaved ${p.unsaved === 1 ? "edit" : "edits"}`} />
            )}
          </div>
          <p className="ui-cv-meta" title={p.meta}>
            {p.meta}
          </p>
        </div>
      </div>

      <div className="ui-cv-top-center">
        <div className="ui-cv-btn-group" role="group" aria-label="History">
          <IconButton label="Undo (Ctrl+Z)" onClick={p.onUndo} disabled={!p.canUndo}>
            <IconArrowBackUp size={20} stroke={1.75} aria-hidden="true" />
          </IconButton>
          <span className="ui-cv-btn-group-sep" aria-hidden="true" />
          <IconButton label="Redo (Ctrl+Shift+Z)" onClick={p.onRedo} disabled={!p.canRedo}>
            <IconArrowForwardUp size={20} stroke={1.75} aria-hidden="true" />
          </IconButton>
        </div>
        <Tooltip label="Show the original image (or hold \)" openDelay={400}>
          <button
            type="button"
            className="ui-cv-compare"
            aria-pressed={p.compare}
            onClick={p.onCompareToggle}
            disabled={p.compareDisabled}
          >
            <IconColumns2 size={18} stroke={1.75} aria-hidden="true" />
            Compare
            <Kbd>\</Kbd>
          </button>
        </Tooltip>
      </div>

      <div className="ui-cv-top-right">
        <Button variant="subtle" onClick={p.onDiscard} disabled={p.unsaved === 0}>
          Discard changes
        </Button>
        <Button
          leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />}
          onClick={p.onSave}
          disabled={p.saveDisabled}
          loading={p.saving}
        >
          {p.saveLabel ?? "Save as new version"}
        </Button>
      </div>
    </header>
  );
}

// ---- Tool rail ----
export interface RailTool {
  id: string;
  label: string;
  shortcut?: string;
  icon: Icon;
  disabled?: boolean;
  disabledReason?: string;
  /** Tools that do something once (switch tab, jump to a section) instead of staying active. */
  action?: () => void;
}

export function ToolRail({
  tools,
  extra,
  active,
  onSelect,
  onShortcuts,
}: {
  tools: RailTool[];
  extra?: RailTool[];
  active: string;
  onSelect: (id: string) => void;
  onShortcuts: () => void;
}) {
  const renderTool = (t: RailTool) => {
    const ToolIcon = t.icon;
    const pressed = !t.action && active === t.id;
    return (
      <Tooltip
        key={t.id}
        position="right"
        openDelay={200}
        label={
          <span className="ui-cv-tip">
            {t.disabled && t.disabledReason ? t.disabledReason : t.label}
            {t.shortcut && !t.disabled && <Kbd>{t.shortcut}</Kbd>}
          </span>
        }
      >
        <button
          type="button"
          className="ui-cv-rail-btn"
          aria-label={t.label}
          aria-pressed={t.action ? undefined : pressed}
          data-active={pressed || undefined}
          disabled={t.disabled}
          onClick={() => (t.action ? t.action() : onSelect(t.id))}
        >
          <ToolIcon size={22} stroke={1.75} aria-hidden="true" />
        </button>
      </Tooltip>
    );
  };
  return (
    <nav className="ui-cv-rail" aria-label="Tools">
      {tools.map(renderTool)}
      {extra && extra.length > 0 && (
        <>
          <span className="ui-cv-rail-sep" aria-hidden="true" />
          {extra.map(renderTool)}
        </>
      )}
      <span className="ui-cv-rail-spacer" />
      <Tooltip position="right" openDelay={200} label={<span className="ui-cv-tip">Keyboard shortcuts <Kbd>?</Kbd></span>}>
        <button type="button" className="ui-cv-rail-btn" aria-label="Keyboard shortcuts" onClick={onShortcuts}>
          <IconKeyboard size={22} stroke={1.75} aria-hidden="true" />
        </button>
      </Tooltip>
    </nav>
  );
}

// ---- Panel tabs (AI edit / Layers) ----
export function PanelTabs({
  value,
  onChange,
  layersCount,
  layersAvailable,
  aiIcon: AiIcon,
  layersIcon: LayersIcon,
}: {
  value: "ai" | "layers";
  onChange: (v: "ai" | "layers") => void;
  layersCount: number;
  layersAvailable: boolean;
  aiIcon: Icon;
  layersIcon: Icon;
}) {
  return (
    <div className="ui-cv-tabs" role="tablist" aria-label="Editor">
      <button
        type="button"
        role="tab"
        className="ui-cv-tab"
        aria-selected={value === "ai"}
        onClick={() => onChange("ai")}
      >
        <AiIcon size={20} stroke={1.75} aria-hidden="true" />
        AI edit
      </button>
      <Tooltip label="This image has no editable layers" disabled={layersAvailable}>
        <button
          type="button"
          role="tab"
          className="ui-cv-tab"
          aria-selected={value === "layers"}
          disabled={!layersAvailable}
          onClick={() => onChange("layers")}
        >
          <LayersIcon size={20} stroke={1.75} aria-hidden="true" />
          Layers
          {layersAvailable && <span className="ui-cv-tab-count">{layersCount}</span>}
        </button>
      </Tooltip>
    </div>
  );
}

// ---- Panel section ----
export function PanelSection({
  title,
  action,
  children,
  id,
}: {
  title: ReactNode;
  action?: ReactNode;
  children: ReactNode;
  id?: string;
}) {
  return (
    <section className="ui-cv-section" id={id}>
      <div className="ui-cv-section-head">
        <h2 className="ui-cv-section-title">{title}</h2>
        {action}
      </div>
      {children}
    </section>
  );
}

// ---- Bottom bar ----
export function CanvasBottomBar({
  zoom,
  onZoomIn,
  onZoomOut,
  onFit,
  info,
  cropGuide,
  onCropGuide,
  onShortcuts,
}: {
  zoom: number;
  onZoomIn: () => void;
  onZoomOut: () => void;
  onFit: () => void;
  info: string;
  cropGuide?: boolean;
  onCropGuide?: (on: boolean) => void;
  onShortcuts: () => void;
}) {
  return (
    <footer className="ui-cv-bottom">
      <div className="ui-cv-zoom" role="group" aria-label="Zoom">
        <button type="button" className="ui-cv-zoom-btn" aria-label="Zoom out (Ctrl+-)" onClick={onZoomOut}>
          <IconMinus size={16} stroke={1.75} aria-hidden="true" />
        </button>
        <span className="ui-cv-zoom-value" aria-live="polite">
          {Math.round(zoom * 100)}%
        </span>
        <button type="button" className="ui-cv-zoom-btn" aria-label="Zoom in (Ctrl+=)" onClick={onZoomIn}>
          <IconPlus size={16} stroke={1.75} aria-hidden="true" />
        </button>
        <button type="button" className="ui-cv-zoom-btn ui-cv-zoom-fit" onClick={onFit}>
          Fit
        </button>
      </div>
      <span className="ui-cv-bottom-info">{info}</span>
      {onCropGuide && (
        <>
          <span className="ui-cv-dot" aria-hidden="true" />
          <Switch
            size="sm"
            label="Show LinkedIn crop guide"
            checked={!!cropGuide}
            onChange={(e) => onCropGuide(e.currentTarget.checked)}
          />
        </>
      )}
      <span className="ui-cv-bottom-spacer" />
      <span className="ui-cv-bottom-hint">
        Hold <Kbd>\</Kbd> to compare with the original
      </span>
      <span className="ui-cv-dot" aria-hidden="true" />
      <button type="button" className="ui-cv-shortcuts-btn" onClick={onShortcuts}>
        <IconKeyboard size={18} stroke={1.75} aria-hidden="true" />
        Shortcuts
        <Kbd>?</Kbd>
      </button>
    </footer>
  );
}

// ---- Shortcuts dialog ----
export function ShortcutsDialog({
  opened,
  onClose,
  groups,
}: {
  opened: boolean;
  onClose: () => void;
  groups: { title: string; items: [string, string][] }[];
}) {
  return (
    <Modal opened={opened} onClose={onClose} title="Keyboard shortcuts" size={560} centered>
      <div className="ui-cv-shortcuts">
        {groups.map((g) => (
          <section key={g.title}>
            <h3 className="ui-cv-section-title">{g.title}</h3>
            <dl>
              {g.items.map(([keys, what]) => (
                <div key={keys + what} className="ui-cv-shortcut-row">
                  <dt>{what}</dt>
                  <dd>
                    {keys.split(" ").map((k) => (
                      <Kbd key={k}>{k}</Kbd>
                    ))}
                  </dd>
                </div>
              ))}
            </dl>
          </section>
        ))}
      </div>
    </Modal>
  );
}
