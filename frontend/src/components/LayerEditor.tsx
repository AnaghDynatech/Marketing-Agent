import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type ReactNode,
  type PointerEvent as ReactPointerEvent,
} from "react";
import { Button } from "@mantine/core";
import {
  IconArrowDown,
  IconArrowUp,
  IconHandStop,
  IconIcons,
  IconPhoto,
  IconPointer,
  IconRestore,
  IconSquare,
  IconSquareRounded,
  IconTrash,
  IconTypography,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import * as api from "../api";
import { ApiError } from "../api";
import type { ImageLayer } from "../api";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import { IconButton } from "./ui/IconButton";
import {
  CanvasBottomBar,
  CanvasTopBar,
  PanelSection,
  ShortcutsDialog,
  ToolRail,
  type RailTool,
} from "./canvas/CanvasChrome";
import { CanvasText } from "./canvas/CanvasText";
import { aspectName, isTyping, useStageZoom } from "./canvas/canvasUtils";

interface Props {
  token: string;
  postId: number;
  backgroundImageLink: string;
  backgroundImageUrl: string;
  initialLayers: ImageLayer[];
  /** The version's current picture, shown while comparing. */
  compareImageUrl: string;
  meta: string;
  versionNumber: string;
  active: boolean;
  tabs: ReactNode;
  saving: boolean;
  onApply: (imageLink: string, imageUrl: string, layers: ImageLayer[]) => void;
  onClose: (dirty: boolean) => void;
}

const MIN_SIZE = 0.03;
const RESERVE = { x: 96, y: 96 + 56 };

const SHORTCUTS = [
  {
    title: "Tools",
    items: [
      ["V", "Move layers"],
      ["H", "Hand (or hold Space)"],
    ] as [string, string][],
  },
  {
    title: "Layers",
    items: [
      ["← ↑ → ↓", "Nudge the selected layer (Shift for bigger steps)"],
      ["Delete", "Delete the selected layer"],
      ["Ctrl Z", "Undo"],
      ["Ctrl Shift Z", "Redo"],
      ["\\", "Hold to compare with the original"],
    ] as [string, string][],
  },
  {
    title: "View",
    items: [
      ["Ctrl =", "Zoom in"],
      ["Ctrl -", "Zoom out"],
      ["Ctrl 0", "Fit to window"],
      ["?", "Show shortcuts"],
    ] as [string, string][],
  },
];

function clamp(v: number, min: number, max: number): number {
  return Math.min(Math.max(v, min), Math.max(min, max));
}

type Corner = "nw" | "ne" | "sw" | "se";
const CORNERS: Corner[] = ["nw", "ne", "sw", "se"];

function layerLabel(layer: ImageLayer): string {
  if (layer.type === "text") return layer.text?.split("\n")[0] || "Headline text";
  if (layer.type === "logo") return "Logo";
  if (layer.type === "icon") return layer.icon ? `Icon: ${layer.icon}` : "Icon";
  if (layer.name && (layer.type === "panel" || layer.type === "shape")) return layer.name;
  if (layer.type === "panel") return "Glass panel";
  if (layer.type === "shape") {
    if (layer.width >= 0.95) return "Band";
    if (layer.height < 0.01) return "Accent bar";
    return "Box";
  }
  return layer.asset_link ? `Asset: ${layer.asset_link.split("_").slice(1).join("_") || layer.asset_link}` : "Asset";
}

function LayerIcon({ layer, size }: { layer: ImageLayer; size: number }) {
  if (layer.type === "text") return <IconTypography size={size} stroke={1.75} aria-hidden="true" />;
  if (layer.type === "panel") return <IconSquareRounded size={size} stroke={1.75} aria-hidden="true" />;
  if (layer.type === "shape") return <IconSquare size={size} stroke={1.75} aria-hidden="true" />;
  if (layer.type === "icon") return <IconIcons size={size} stroke={1.75} aria-hidden="true" />;
  return <IconPhoto size={size} stroke={1.75} aria-hidden="true" />;
}

// Matches the server's glass panel (visual_agent/compositor.py): corner radius from the layer (6% of
// the picture's shorter side when it has none), and a side touching the picture's edge runs off it,
// so only corners facing into the picture are rounded.
const PANEL_DEFAULT_CORNERS = ["tr", "br"];
const PANEL_RADIUS = 0.06;
const EDGE = 0.002;

// A post design's panels, buttons and bars (visual_agent/styled_text.py): square unless `corners`
// says otherwise, radius from the layer (3% of the shorter side when it has none).
const SHAPE_RADIUS = 0.03;

type Dims = { width: number; height: number } | null;

function panelRadii(layer: ImageLayer, dims: Dims): Record<string, string> {
  return cornerRadii(layer, dims, layer.radius ?? PANEL_RADIUS, layer.corners ?? PANEL_DEFAULT_CORNERS);
}

// A pointed side's depth (server: styled_text.POINT_DEPTH): 35% of the shape's height, at most half its width.
const POINT_DEPTH = 0.35;

function shapeStyle(layer: ImageLayer, dims: Dims): CSSProperties {
  // The colours are the layer's own data from the server, passed as custom properties; the point's depth is
  // geometry, like the layer's position.
  const aspect = dims ? (layer.height * dims.height) / (layer.width * dims.width) : layer.height / layer.width;
  return {
    ...cornerRadii(layer, dims, layer.radius ?? SHAPE_RADIUS, layer.corners ?? []),
    ...(layer.color ? { "--layer-color": layer.color } : {}),
    ...(layer.color_to ? { "--layer-color-to": layer.color_to } : {}),
    ...(layer.outline ? { "--layer-outline": layer.outline } : {}),
    ...(layer.point === "right" ? { "--layer-point": `${Math.min(aspect * POINT_DEPTH, 0.5) * 100}%` } : {}),
  } as CSSProperties;
}

function cornerRadii(layer: ImageLayer, dims: Dims, share: number, corners: string[]): Record<string, string> {
  const radius = dims ? (share * Math.min(dims.width, dims.height) * 100) / dims.width : share * 100;
  const atLeft = layer.x <= EDGE;
  const atTop = layer.y <= EDGE;
  const atRight = layer.x + layer.width >= 1 - EDGE;
  const atBottom = layer.y + layer.height >= 1 - EDGE;
  const round = (key: string, onEdge: boolean) => (corners.includes(key) && !onEdge ? `${radius}cqw` : "0");
  return {
    borderTopLeftRadius: round("tl", atTop || atLeft),
    borderTopRightRadius: round("tr", atTop || atRight),
    borderBottomRightRadius: round("br", atBottom || atRight),
    borderBottomLeftRadius: round("bl", atBottom || atLeft),
  };
}

const sameLayers = (a: ImageLayer[], b: ImageLayer[]) => JSON.stringify(a) === JSON.stringify(b);

// Layers workspace of the canvas window: real DOM elements over the background (drag to
// move, corners to resize), live preview with no server calls; "Save as new version"
// renders the final PNG once (api.renderLayers) and hands it to the page's confirm step.
export default function LayerEditor({
  token,
  postId,
  backgroundImageLink,
  backgroundImageUrl,
  initialLayers,
  compareImageUrl,
  meta,
  versionNumber,
  active,
  tabs,
  saving,
  onApply,
  onClose,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const dragStartRef = useRef<ImageLayer[] | null>(null);
  const panRef = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const [layers, setLayers] = useState<ImageLayer[]>(() => initialLayers.map((l) => ({ ...l })));
  // Latest layers for pointer-up handlers registered at drag start.
  const layersRef = useRef<ImageLayer[]>(layers);
  const [past, setPast] = useState<ImageLayer[][]>([]);
  const [future, setFuture] = useState<ImageLayer[][]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [rendering, setRendering] = useState(false);
  const [dims, setDims] = useState<{ width: number; height: number } | null>(null);
  const [tool, setTool] = useState<"move" | "hand">("move");
  const [spaceHeld, setSpaceHeld] = useState(false);
  const [compareToggle, setCompareToggle] = useState(false);
  const [compareHeld, setCompareHeld] = useState(false);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);

  const { stageRef, zoom, zoomIn, zoomOut, fitToStage } = useStageZoom(dims, RESERVE);
  const effectiveTool = spaceHeld ? "hand" : tool;
  const compareOn = compareToggle || compareHeld;
  const dirty = !sameLayers(layers, initialLayers);
  const unsaved = dirty ? Math.max(1, past.length) : 0;
  const selected = layers.find((l) => l.id === selectedId) ?? null;

  useEffect(() => {
    layersRef.current = layers;
  }, [layers]);

  function commit(next: ImageLayer[]) {
    setPast((p) => [...p, layers]);
    setFuture([]);
    setLayers(next);
  }
  function undo() {
    if (past.length === 0) return;
    setFuture((f) => [layers, ...f]);
    setLayers(past[past.length - 1]);
    setPast((p) => p.slice(0, -1));
  }
  function redo() {
    if (future.length === 0) return;
    setPast((p) => [...p, layers]);
    setLayers(future[0]);
    setFuture((f) => f.slice(1));
  }

  function updateLayer(id: string, patch: Partial<ImageLayer>) {
    setLayers((prev) => prev.map((l) => (l.id === id ? { ...l, ...patch } : l)));
  }

  // A drag records one undo step: the layers as they were when it started.
  function beginDrag() {
    dragStartRef.current = layers;
  }
  function endDrag() {
    const before = dragStartRef.current;
    dragStartRef.current = null;
    if (!before || sameLayers(before, layersRef.current)) return;
    setPast((p) => [...p, before]);
    setFuture([]);
  }

  function handleDragStart(e: ReactPointerEvent, layer: ImageLayer) {
    if (effectiveTool !== "move") return;
    e.stopPropagation();
    e.preventDefault();
    const container = containerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const startX = e.clientX;
    const startY = e.clientY;
    setSelectedId(layer.id);
    beginDrag();

    function onMove(ev: PointerEvent) {
      const dx = (ev.clientX - startX) / rect.width;
      const dy = (ev.clientY - startY) / rect.height;
      updateLayer(layer.id, {
        x: clamp(layer.x + dx, 0, 1 - layer.width),
        y: clamp(layer.y + dy, 0, 1 - layer.height),
      });
    }
    function onUp() {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      endDrag();
    }
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  function handleResizeStart(e: ReactPointerEvent, layer: ImageLayer, corner: Corner) {
    e.stopPropagation();
    e.preventDefault();
    const container = containerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const startX = e.clientX;
    const startY = e.clientY;
    const start = { x: layer.x, y: layer.y, width: layer.width, height: layer.height };
    setSelectedId(layer.id);
    beginDrag();

    function onMove(ev: PointerEvent) {
      const dx = (ev.clientX - startX) / rect.width;
      const dy = (ev.clientY - startY) / rect.height;
      let { x, y, width, height } = start;
      if (corner === "ne" || corner === "se") {
        width = clamp(start.width + dx, MIN_SIZE, 1 - start.x);
      } else {
        width = clamp(start.width - dx, MIN_SIZE, start.x + start.width);
        x = start.x + start.width - width;
      }
      if (corner === "sw" || corner === "se") {
        height = clamp(start.height + dy, MIN_SIZE, 1 - start.y);
      } else {
        height = clamp(start.height - dy, MIN_SIZE, start.y + start.height);
        y = start.y + start.height - height;
      }
      updateLayer(layer.id, { x, y, width, height });
    }
    function onUp() {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
      endDrag();
    }
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  function moveInStack(id: string, direction: 1 | -1) {
    const idx = layers.findIndex((l) => l.id === id);
    const newIdx = idx + direction;
    if (idx === -1 || newIdx < 0 || newIdx >= layers.length) return;
    const copy = [...layers];
    [copy[idx], copy[newIdx]] = [copy[newIdx], copy[idx]];
    commit(copy);
  }

  function deleteLayer(id: string) {
    commit(layers.filter((l) => l.id !== id));
    setSelectedId((prev) => (prev === id ? null : prev));
  }

  function nudge(id: string, dx: number, dy: number) {
    commit(
      layers.map((l) =>
        l.id === id ? { ...l, x: clamp(l.x + dx, 0, 1 - l.width), y: clamp(l.y + dy, 0, 1 - l.height) } : l,
      ),
    );
  }

  function handleReset() {
    commit(initialLayers.map((l) => ({ ...l })));
    setSelectedId(null);
  }

  function discardAll() {
    setLayers(initialLayers.map((l) => ({ ...l })));
    setPast([]);
    setFuture([]);
    setSelectedId(null);
    setConfirmDiscard(false);
  }

  async function handleRenderAndUse() {
    setRendering(true);
    try {
      const result = await api.renderLayers(token, postId, backgroundImageLink, layers);
      onApply(result.image_link, api.imageUrl(result.image_url), layers);
    } catch (err) {
      notify.error({
        title: "Could not render this layout",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setRendering(false);
    }
  }

  // ---- Keyboard ----
  useEffect(() => {
    if (!active) return;
    function onKeyDown(e: KeyboardEvent) {
      if (isTyping(e)) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) redo();
        else undo();
        return;
      }
      if (mod && (e.key === "=" || e.key === "+")) {
        e.preventDefault();
        zoomIn();
        return;
      }
      if (mod && e.key === "-") {
        e.preventDefault();
        zoomOut();
        return;
      }
      if (mod && e.key === "0") {
        e.preventDefault();
        fitToStage();
        return;
      }
      if (mod || e.altKey) return;
      if (e.key === "\\") {
        e.preventDefault();
        setCompareHeld(true);
      } else if (e.key === " ") {
        e.preventDefault();
        if (!e.repeat) setSpaceHeld(true);
      } else if (e.key === "?") setShowShortcuts(true);
      else if (e.key.toLowerCase() === "v") setTool("move");
      else if (e.key.toLowerCase() === "h") setTool("hand");
      else if (e.key === "Escape") setSelectedId(null);
      else if (selected && (e.key === "Delete" || e.key === "Backspace")) {
        e.preventDefault();
        deleteLayer(selected.id);
      } else if (selected && e.key.startsWith("Arrow")) {
        e.preventDefault();
        const step = e.shiftKey ? 0.02 : 0.005;
        const dx = e.key === "ArrowLeft" ? -step : e.key === "ArrowRight" ? step : 0;
        const dy = e.key === "ArrowUp" ? -step : e.key === "ArrowDown" ? step : 0;
        nudge(selected.id, dx, dy);
      }
    }
    function onKeyUp(e: KeyboardEvent) {
      if (e.key === "\\") setCompareHeld(false);
      if (e.key === " ") setSpaceHeld(false);
    }
    window.addEventListener("keydown", onKeyDown);
    window.addEventListener("keyup", onKeyUp);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      window.removeEventListener("keyup", onKeyUp);
    };
  });

  function handleStagePointerDown(e: ReactPointerEvent<HTMLDivElement>) {
    if (effectiveTool !== "hand") {
      setSelectedId(null);
      return;
    }
    const el = stageRef.current;
    if (!el) return;
    el.setPointerCapture(e.pointerId);
    panRef.current = { x: e.clientX, y: e.clientY, left: el.scrollLeft, top: el.scrollTop };
  }
  function handleStagePointerMove(e: ReactPointerEvent<HTMLDivElement>) {
    const el = stageRef.current;
    const pan = panRef.current;
    if (!el || !pan) return;
    el.scrollLeft = pan.left - (e.clientX - pan.x);
    el.scrollTop = pan.top - (e.clientY - pan.y);
  }

  const tools: RailTool[] = [
    { id: "move", label: "Move layers", shortcut: "V", icon: IconPointer },
    { id: "hand", label: "Hand", shortcut: "H", icon: IconHandStop },
  ];

  const selectedIdx = selected ? layers.findIndex((l) => l.id === selected.id) : -1;

  return (
    <div className="ui-cv">
      <CanvasTopBar
        meta={meta}
        unsaved={unsaved}
        canUndo={past.length > 0}
        canRedo={future.length > 0}
        onUndo={undo}
        onRedo={redo}
        compare={compareOn}
        onCompareToggle={() => setCompareToggle((v) => !v)}
        onDiscard={() => setConfirmDiscard(true)}
        onSave={handleRenderAndUse}
        saveDisabled={!dirty || rendering}
        saving={rendering || saving}
        onClose={() => onClose(dirty)}
      />

      <div className="ui-cv-main">
        <ToolRail
          tools={tools}
          active={effectiveTool}
          onSelect={(id) => setTool(id as "move" | "hand")}
          onShortcuts={() => setShowShortcuts(true)}
        />

        <div className="ui-cv-stage">
          <div
            ref={stageRef}
            className="ui-cv-scroll"
            data-tool={effectiveTool}
            onPointerDown={handleStagePointerDown}
            onPointerMove={handleStagePointerMove}
            onPointerUp={() => (panRef.current = null)}
            onPointerCancel={() => (panRef.current = null)}
            onWheel={(e) => {
              if (!e.ctrlKey) return;
              e.preventDefault();
              if (e.deltaY < 0) zoomIn();
              else zoomOut();
            }}
          >
            <div className="ui-cv-scroll-inner">
              <div
                ref={containerRef}
                className="ui-cv-art ui-cv-art-layers"
                style={dims ? { width: dims.width * zoom, height: dims.height * zoom } : undefined}
              >
                {dims && (
                  <span className="ui-cv-art-label">
                    {dims.width} × {dims.height} · {aspectName(dims.width, dims.height)}
                  </span>
                )}
                <div className="ui-cv-art-clip">
                  <img
                    src={backgroundImageUrl}
                    className="ui-cv-layer-bg"
                    alt=""
                    draggable={false}
                    onLoad={(e) =>
                      setDims({ width: e.currentTarget.naturalWidth, height: e.currentTarget.naturalHeight })
                    }
                  />
                  {!compareOn &&
                    layers.map((layer) => {
                      const isSelected = layer.id === selectedId;
                      return (
                        <div
                          key={layer.id}
                          className="ui-cv-layer"
                          data-kind={layer.type}
                          data-selected={isSelected || undefined}
                          data-tool={effectiveTool}
                          style={{
                            left: `${layer.x * 100}%`,
                            top: `${layer.y * 100}%`,
                            width: `${layer.width * 100}%`,
                            height: `${layer.height * 100}%`,
                          }}
                          onPointerDown={(e) => handleDragStart(e, layer)}
                          onClick={(e) => e.stopPropagation()}
                        >
                          {layer.type === "text" ? (
                            <CanvasText layer={layer} dims={dims} zoom={zoom} />
                          ) : layer.type === "panel" ? (
                            <div className="ui-cv-layer-panel" style={panelRadii(layer, dims)} />
                          ) : layer.type === "shape" ? (
                            <div
                              className="ui-cv-layer-shape"
                              data-gradient={layer.color_to ? true : undefined}
                              data-outline={layer.outline ? true : undefined}
                              data-point={layer.point ?? undefined}
                              style={shapeStyle(layer, dims)}
                            />
                          ) : layer.type === "icon" ? (
                            <svg
                              className="ui-cv-layer-icon"
                              viewBox="0 0 24 24"
                              aria-hidden="true"
                              style={layer.color ? ({ "--layer-color": layer.color } as CSSProperties) : undefined}
                            >
                              {(layer.paths ?? []).map((d, i) => (
                                <path key={i} d={d} />
                              ))}
                            </svg>
                          ) : (
                            layer.asset_link && (
                              <img
                                className="ui-cv-layer-asset"
                                src={api.imageUrl(`/assets/files/${layer.asset_link}`)}
                                alt=""
                                draggable={false}
                              />
                            )
                          )}
                          {isSelected &&
                            CORNERS.map((corner) => (
                              <span
                                key={corner}
                                className="ui-cv-layer-handle"
                                data-corner={corner}
                                onPointerDown={(e) => handleResizeStart(e, layer, corner)}
                              />
                            ))}
                        </div>
                      );
                    })}
                  {compareOn && <img className="ui-cv-layer-img" src={compareImageUrl} alt="" />}
                </div>
                {compareOn && <span className="ui-cv-tag ui-cv-tag-tl">Original · version {versionNumber}</span>}
              </div>
            </div>
          </div>

          <div className="ui-cv-toolbar" role="toolbar" aria-label="Tool options">
            {effectiveTool === "hand" ? (
              <>
                <span className="ui-cv-toolbar-tool">
                  <IconHandStop size={18} stroke={1.75} aria-hidden="true" />
                  Hand
                </span>
                <span className="ui-cv-toolbar-hint">Drag to move around the picture. Zoom with Ctrl + scroll.</span>
              </>
            ) : selected ? (
              <>
                <span className="ui-cv-toolbar-tool">
                  <LayerIcon layer={selected} size={18} />
                  <span className="ui-cv-toolbar-name">{layerLabel(selected)}</span>
                </span>
                <span className="ui-cv-toolbar-sep" aria-hidden="true" />
                <Button
                  variant="subtle"
                  leftSection={<IconArrowUp size={16} stroke={1.75} aria-hidden="true" />}
                  onClick={() => moveInStack(selected.id, 1)}
                  disabled={selectedIdx === layers.length - 1}
                >
                  Bring forward
                </Button>
                <Button
                  variant="subtle"
                  leftSection={<IconArrowDown size={16} stroke={1.75} aria-hidden="true" />}
                  onClick={() => moveInStack(selected.id, -1)}
                  disabled={selectedIdx === 0}
                >
                  Send backward
                </Button>
                <Button
                  variant="subtle"
                  className="ui-cv-danger"
                  leftSection={<IconTrash size={16} stroke={1.75} aria-hidden="true" />}
                  onClick={() => deleteLayer(selected.id)}
                >
                  Delete
                </Button>
              </>
            ) : (
              <>
                <span className="ui-cv-toolbar-tool">
                  <IconPointer size={18} stroke={1.75} aria-hidden="true" />
                  Move
                </span>
                <span className="ui-cv-toolbar-hint">Click a layer to select it. Drag to move, drag a corner to resize.</span>
              </>
            )}
          </div>
        </div>

        <aside className="ui-cv-panel" aria-label="Layers">
          {tabs}
          <div className="ui-cv-panel-body">
            <PanelSection title="Layers · front to back">
              {layers.length === 0 ? (
                <p className="ui-cv-note">No layers left. The image will show just the background.</p>
              ) : (
                <ol className="ui-cv-layer-list">
                  {[...layers]
                    .map((layer, idx) => ({ layer, idx }))
                    .reverse()
                    .map(({ layer, idx }) => (
                      <li key={layer.id} className="ui-cv-layer-row" data-selected={layer.id === selectedId || undefined}>
                        <button
                          type="button"
                          className="ui-cv-layer-select"
                          aria-pressed={layer.id === selectedId}
                          onClick={() => setSelectedId(layer.id)}
                        >
                          <span className="ui-cv-history-icon">
                            <LayerIcon layer={layer} size={16} />
                          </span>
                          <span className="ui-cv-history-label" title={layerLabel(layer)}>
                            {layerLabel(layer)}
                          </span>
                        </button>
                        <IconButton
                          label="Bring forward"
                          disabled={idx === layers.length - 1}
                          onClick={() => moveInStack(layer.id, 1)}
                        >
                          <IconArrowUp size={16} stroke={1.75} aria-hidden="true" />
                        </IconButton>
                        <IconButton label="Send backward" disabled={idx === 0} onClick={() => moveInStack(layer.id, -1)}>
                          <IconArrowDown size={16} stroke={1.75} aria-hidden="true" />
                        </IconButton>
                        <IconButton label="Delete layer" danger onClick={() => deleteLayer(layer.id)}>
                          <IconTrash size={16} stroke={1.75} aria-hidden="true" />
                        </IconButton>
                      </li>
                    ))}
                </ol>
              )}
              <p className="ui-cv-note">
                The order decides which layer sits in front when they overlap. Nothing is saved until you save as a new
                version.
              </p>
            </PanelSection>
            <PanelSection title="Layout">
              <Button
                variant="default"
                fullWidth
                leftSection={<IconRestore size={18} stroke={1.75} aria-hidden="true" />}
                onClick={handleReset}
                disabled={sameLayers(layers, initialLayers)}
              >
                Reset to default layout
              </Button>
            </PanelSection>
          </div>
        </aside>
      </div>

      <CanvasBottomBar
        zoom={zoom}
        onZoomIn={zoomIn}
        onZoomOut={zoomOut}
        onFit={fitToStage}
        info={dims ? `${dims.width} × ${dims.height} px · ${layers.length} ${layers.length === 1 ? "layer" : "layers"}` : "Loading image…"}
        onShortcuts={() => setShowShortcuts(true)}
      />

      <ShortcutsDialog opened={showShortcuts} onClose={() => setShowShortcuts(false)} groups={SHORTCUTS} />
      <ConfirmDialog
        opened={confirmDiscard}
        title="Discard changes"
        confirmLabel="Discard changes"
        danger
        onClose={() => setConfirmDiscard(false)}
        onConfirm={discardAll}
      >
        Discard your layer changes? Version {versionNumber} isn't changed.
      </ConfirmDialog>
    </div>
  );
}
