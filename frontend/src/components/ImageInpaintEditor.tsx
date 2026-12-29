import { useEffect, useRef, useState, type PointerEvent as ReactPointerEvent, type ReactNode } from "react";
import { Button, Loader, SegmentedControl, Slider, Tooltip } from "@mantine/core";
import {
  IconArrowBackUp,
  IconArrowLeft,
  IconArrowRight,
  IconBrush,
  IconChevronLeft,
  IconChevronRight,
  IconEraser,
  IconEye,
  IconHandStop,
  IconInfoCircle,
  IconMarquee2,
  IconPhoto,
  IconPhotoPlus,
  IconPointer,
  IconRefresh,
  IconSparkles,
  IconSquarePlus,
  IconSquareRoundedCheck,
  IconTrash,
  IconTypography,
  IconWand,
  IconCheck,
  IconSwitchHorizontal,
} from "@tabler/icons-react";
import { notify } from "../lib/notify";
import { formatTime } from "../lib/format";
import * as api from "../api";
import { ApiError } from "../api";
import { ConfirmDialog } from "./ui/ConfirmDialog";
import {
  CanvasBottomBar,
  CanvasTopBar,
  Kbd,
  PanelSection,
  ShortcutsDialog,
  ToolRail,
  type RailTool,
} from "./canvas/CanvasChrome";
import { aspectName, fileKind, isTyping, tokenColor, useStageZoom } from "./canvas/canvasUtils";

interface Point {
  x: number;
  y: number;
}

interface Stroke {
  points: Point[];
  brushSize: number;
  /** Eraser strokes remove selection instead of adding it. */
  erase: boolean;
}

interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

type Tool = "move" | "brush" | "rect" | "eraser" | "hand";
type EditMode = "fill" | "sticker";
type Handle = "nw" | "n" | "ne" | "e" | "se" | "s" | "sw" | "w";
const HANDLES: Handle[] = ["nw", "n", "ne", "e", "se", "s", "sw", "w"];

type RectDrag =
  | { mode: "new"; start: Point }
  | { mode: "move"; start: Point; startRect: Rect }
  | { mode: "resize"; start: Point; startRect: Rect; handle: Handle };

interface HistoryEntry {
  imageLink: string;
  imageUrl: string;
  label: string;
  kind: "original" | "fill" | "sticker";
  at: Date;
}

interface Pending {
  variations: api.InpaintVariation[];
  index: number;
  prompt: string;
  bbox: Rect;
}

interface Props {
  token: string;
  postId: number;
  initialImageUrl: string;
  initialImageLink: string;
  /** "Post #45 · LinkedIn · Version 5 · topic" */
  meta: string;
  versionNumber: string;
  /** Only the visible editor listens to the keyboard. */
  active: boolean;
  tabs: ReactNode;
  layersAvailable: boolean;
  onOpenLayers: () => void;
  saving: boolean;
  onApply: (imageLink: string, imageUrl: string) => void;
  onClose: (dirty: boolean) => void;
}

// Stage padding around the picture: room for the floating tool bar above and the
// prompt box below, so "Fit" never hides the image behind them.
const RESERVE = { x: 96, y: 96 + 188 };

const SHORTCUTS = [
  {
    title: "Tools",
    items: [
      ["V", "Move selection"],
      ["B", "Brush"],
      ["M", "Select area"],
      ["E", "Eraser"],
      ["H", "Hand (or hold Space)"],
      ["[ ]", "Brush size"],
    ] as [string, string][],
  },
  {
    title: "Edits",
    items: [
      ["Ctrl Z", "Undo edit"],
      ["Ctrl Shift Z", "Redo edit"],
      ["\\", "Hold to compare with the original"],
      ["Esc", "Discard variations, or clear the selection"],
    ] as [string, string][],
  },
  {
    title: "Variations",
    items: [
      ["← →", "Switch variation"],
      ["Enter", "Keep variation"],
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

/** The brand assets that can be pasted exactly: raster files only. None until both are read. */
function rasterAssets(items?: api.AssetItem[], config?: api.AssetsConfig): api.AssetItem[] {
  const plain = (extension: string) => extension.toLowerCase().replace(/^\./, "");
  const raster = new Set(config?.raster_extensions.map(plain));
  return items?.filter((a) => raster.has(plain(a.file_extension))) ?? [];
}

function toCanvasCoords(e: { clientX: number; clientY: number }, canvas: HTMLCanvasElement): Point {
  const rect = canvas.getBoundingClientRect();
  const scaleX = canvas.width / rect.width;
  const scaleY = canvas.height / rect.height;
  return { x: (e.clientX - rect.left) * scaleX, y: (e.clientY - rect.top) * scaleY };
}

function handlePositions(r: Rect): Record<Handle, Point> {
  return {
    nw: { x: r.x, y: r.y },
    n: { x: r.x + r.width / 2, y: r.y },
    ne: { x: r.x + r.width, y: r.y },
    e: { x: r.x + r.width, y: r.y + r.height / 2 },
    se: { x: r.x + r.width, y: r.y + r.height },
    s: { x: r.x + r.width / 2, y: r.y + r.height },
    sw: { x: r.x, y: r.y + r.height },
    w: { x: r.x, y: r.y + r.height / 2 },
  };
}

function hitHandle(point: Point, r: Rect, radius: number): Handle | null {
  const positions = handlePositions(r);
  for (const name of HANDLES) {
    const p = positions[name];
    if (Math.hypot(point.x - p.x, point.y - p.y) <= radius) return name;
  }
  return null;
}

function pointInRect(point: Point, r: Rect): boolean {
  return point.x >= r.x && point.x <= r.x + r.width && point.y >= r.y && point.y <= r.y + r.height;
}

function resizeRect(start: Rect, handle: Handle, dx: number, dy: number): Rect {
  let { x, y, width, height } = start;
  if (handle.includes("w")) {
    x = start.x + dx;
    width = start.width - dx;
  } else if (handle.includes("e")) {
    width = start.width + dx;
  }
  if (handle.includes("n")) {
    y = start.y + dy;
    height = start.height - dy;
  } else if (handle.includes("s")) {
    height = start.height + dy;
  }
  if (width < 0) {
    x += width;
    width = -width;
  }
  if (height < 0) {
    y += height;
    height = -height;
  }
  return { x, y, width, height };
}

// A crop of `bbox` from a full-size variation, for the panel thumbnails.
function VariationCrop({ src, bbox, dims }: { src: string; bbox: Rect; dims: { width: number; height: number } }) {
  const w = Math.max(1, bbox.width);
  const h = Math.max(1, bbox.height);
  // The tile's shape is clamped, so the vertical offset is measured against the tile height.
  const aspect = Math.min(3, Math.max(1.2, w / h));
  const extraY = (w / aspect - h) / 2; // centre the crop when the tile is taller than it
  return (
    <span className="ui-cv-crop-thumb" style={{ aspectRatio: `${aspect}` }}>
      <img
        src={src}
        alt=""
        draggable={false}
        style={{
          width: `${(dims.width / w) * 100}%`,
          left: `${(-bbox.x / w) * 100}%`,
          top: `${((-bbox.y + extraY) * aspect * 100) / w}%`,
        }}
      />
    </span>
  );
}

// AI edit workspace of the canvas window: tool rail, picture with selection, floating
// tool options and prompt box, and the side panel (mode, quick prompts, brand assets,
// variations, history). The API calls are the same as before: inpaintImage per Generate.
export default function ImageInpaintEditor({
  token,
  postId,
  initialImageUrl,
  initialImageLink,
  meta,
  versionNumber,
  active,
  tabs,
  layersAvailable,
  onOpenLayers,
  saving,
  onApply,
  onClose,
}: Props) {
  const baseCanvasRef = useRef<HTMLCanvasElement>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement>(null);
  const selCanvasRef = useRef<HTMLCanvasElement | null>(null);
  const strokesRef = useRef<Stroke[]>([]);
  const drawingRef = useRef(false);
  const rectRef = useRef<Rect | null>(null);
  const rectDragRef = useRef<RectDrag | null>(null);
  const panRef = useRef<{ x: number; y: number; left: number; top: number } | null>(null);
  const colorsRef = useRef<{ fill: string; outline: string; handle: string } | null>(null);
  const zoomRef = useRef(1);
  // While variations are reviewed the selection shows as an outline only (no tint over the result).
  const outlineOnlyRef = useRef(false);
  const promptRef = useRef<HTMLTextAreaElement>(null);
  const assetsRef = useRef<HTMLDivElement>(null);

  // Every kept result (variation or sticker) adds an entry; Undo/Redo move through them.
  const [history, setHistory] = useState<HistoryEntry[]>(() => [
    {
      imageLink: initialImageLink,
      imageUrl: initialImageUrl,
      label: `Original · version ${versionNumber}`,
      kind: "original",
      at: new Date(),
    },
  ]);
  const [historyIndex, setHistoryIndex] = useState(0);
  const currentImageLink = history[historyIndex].imageLink;
  const currentImageUrl = history[historyIndex].imageUrl;

  const [dims, setDims] = useState<{ width: number; height: number } | null>(null);
  const [tool, setTool] = useState<Tool>("rect");
  const [spaceHeld, setSpaceHeld] = useState(false);
  const [editMode, setEditMode] = useState<EditMode>("fill");
  const [brushSize, setBrushSize] = useState(60);
  const [variationCount, setVariationCount] = useState(3);
  const [prompt, setPrompt] = useState("");
  const [generating, setGenerating] = useState(false);
  const [strokeCount, setStrokeCount] = useState(0);
  // Strokes that add to the selection (eraser strokes don't count).
  const [paintCount, setPaintCount] = useState(0);
  const [rectSize, setRectSize] = useState<{ w: number; h: number } | null>(null);
  const [inverted, setInverted] = useState(false);
  const [pending, setPending] = useState<Pending | null>(null);
  const [compareToggle, setCompareToggle] = useState(false);
  const [compareHeld, setCompareHeld] = useState(false);
  const [cropGuide, setCropGuide] = useState(false);
  const [showShortcuts, setShowShortcuts] = useState(false);
  const [confirmDiscard, setConfirmDiscard] = useState(false);
  const [showAllHistory, setShowAllHistory] = useState(false);
  const [assets, setAssets] = useState(() => rasterAssets(api.peekAssets()?.data, api.peekAssetsConfig()?.data));

  const { stageRef, zoom, zoomIn, zoomOut, fitToStage } = useStageZoom(dims, RESERVE);
  const effectiveTool: Tool = spaceHeld ? "hand" : tool;
  const compareOn = compareToggle || compareHeld;

  // Brand assets that can be pasted exactly (raster files only).
  useEffect(() => {
    Promise.all([api.listAssets(), api.getAssetsConfig()])
      .then(([items, config]) => setAssets(rasterAssets(items, config)))
      .catch(() => setAssets([]));
  }, []);

  useEffect(() => {
    const img = new Image();
    img.onload = () => {
      setDims({ width: img.naturalWidth, height: img.naturalHeight });
      const base = baseCanvasRef.current;
      const overlay = overlayCanvasRef.current;
      if (!base || !overlay) return;
      base.width = img.naturalWidth;
      base.height = img.naturalHeight;
      overlay.width = img.naturalWidth;
      overlay.height = img.naturalHeight;
      base.getContext("2d")?.drawImage(img, 0, 0);
      overlay.getContext("2d")?.clearRect(0, 0, overlay.width, overlay.height);
      strokesRef.current = [];
      rectRef.current = null;
      setStrokeCount(0);
      setPaintCount(0);
      setRectSize(null);
      setInverted(false);
      setPending(null);
    };
    img.src = currentImageUrl;
  }, [currentImageUrl]);

  // ---- Selection: one opaque canvas (brush + area - eraser, optionally inverted) ----
  function buildSelection(): HTMLCanvasElement | null {
    if (!dims) return null;
    let sel = selCanvasRef.current;
    if (!sel) {
      sel = document.createElement("canvas");
      selCanvasRef.current = sel;
    }
    sel.width = dims.width;
    sel.height = dims.height;
    const ctx = sel.getContext("2d");
    if (!ctx) return null;
    const paint = colorsRef.current?.handle ?? tokenColor("--canvas-handle");
    ctx.fillStyle = paint;
    ctx.strokeStyle = paint;
    ctx.lineCap = "round";
    ctx.lineJoin = "round";
    const r = rectRef.current;
    if (r) ctx.fillRect(r.x, r.y, r.width, r.height);
    for (const stroke of strokesRef.current) {
      ctx.globalCompositeOperation = stroke.erase ? "destination-out" : "source-over";
      ctx.lineWidth = stroke.brushSize;
      ctx.beginPath();
      stroke.points.forEach((p, i) => (i === 0 ? ctx.moveTo(p.x, p.y) : ctx.lineTo(p.x, p.y)));
      if (stroke.points.length === 1) ctx.lineTo(stroke.points[0].x + 0.01, stroke.points[0].y);
      ctx.stroke();
    }
    ctx.globalCompositeOperation = "source-over";
    if (inverted && (r || strokesRef.current.some((s) => !s.erase))) {
      ctx.globalCompositeOperation = "xor";
      ctx.fillRect(0, 0, dims.width, dims.height);
      ctx.globalCompositeOperation = "source-over";
    }
    return sel;
  }

  function redrawOverlay() {
    const overlay = overlayCanvasRef.current;
    if (!overlay || !dims) return;
    const ctx = overlay.getContext("2d");
    if (!ctx) return;
    if (!colorsRef.current) {
      colorsRef.current = {
        fill: tokenColor("--canvas-selection"),
        outline: tokenColor("--canvas-outline"),
        handle: tokenColor("--canvas-handle"),
      };
    }
    const colors = colorsRef.current;
    const scale = 1 / zoomRef.current;
    ctx.clearRect(0, 0, overlay.width, overlay.height);

    const sel = outlineOnlyRef.current ? null : buildSelection();
    if (sel) {
      ctx.save();
      ctx.drawImage(sel, 0, 0);
      ctx.globalCompositeOperation = "source-in";
      ctx.fillStyle = colors.fill;
      ctx.fillRect(0, 0, overlay.width, overlay.height);
      ctx.restore();
    }

    const r = rectRef.current;
    if (r) {
      ctx.save();
      ctx.lineWidth = 1.5 * scale;
      ctx.strokeStyle = colors.handle;
      ctx.strokeRect(r.x, r.y, r.width, r.height);
      ctx.setLineDash([6 * scale, 4 * scale]);
      ctx.strokeStyle = colors.outline;
      ctx.strokeRect(r.x, r.y, r.width, r.height);
      ctx.setLineDash([]);
      const size = 10 * scale;
      const positions = handlePositions(r);
      for (const name of HANDLES) {
        const p = positions[name];
        ctx.fillStyle = colors.handle;
        ctx.fillRect(p.x - size / 2, p.y - size / 2, size, size);
        ctx.strokeStyle = colors.outline;
        ctx.lineWidth = 1.5 * scale;
        ctx.strokeRect(p.x - size / 2, p.y - size / 2, size, size);
      }
      ctx.restore();
    }
  }

  // Keep handle sizes constant on screen when the zoom changes; redraw after invert and
  // when a variation review starts or ends.
  useEffect(() => {
    zoomRef.current = zoom;
    outlineOnlyRef.current = !!pending;
    redrawOverlay();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [zoom, inverted, dims, pending]);

  function syncRectSize() {
    const r = rectRef.current;
    setRectSize(r && r.width > 1 && r.height > 1 ? { w: Math.round(r.width), h: Math.round(r.height) } : null);
  }

  // ---- Pointer: tools on the picture, hand anywhere on the stage ----
  function handlePointerDown(e: ReactPointerEvent<HTMLCanvasElement>) {
    const overlay = overlayCanvasRef.current;
    if (!overlay || generating || pending || !dims) return;
    overlay.setPointerCapture(e.pointerId);
    const point = toCanvasCoords(e, overlay);

    if (effectiveTool === "rect" || effectiveTool === "move") {
      const radius = 12 / zoomRef.current;
      const existing = rectRef.current;
      if (existing) {
        const handle = hitHandle(point, existing, radius);
        if (handle) {
          rectDragRef.current = { mode: "resize", start: point, startRect: existing, handle };
          return;
        }
        if (pointInRect(point, existing)) {
          rectDragRef.current = { mode: "move", start: point, startRect: existing };
          return;
        }
      }
      if (effectiveTool === "move") return;
      rectDragRef.current = { mode: "new", start: point };
      rectRef.current = { x: point.x, y: point.y, width: 0, height: 0 };
      redrawOverlay();
      return;
    }

    if (effectiveTool === "brush" || effectiveTool === "eraser") {
      drawingRef.current = true;
      strokesRef.current.push({ points: [point], brushSize, erase: effectiveTool === "eraser" });
      redrawOverlay();
    }
  }

  function handlePointerMove(e: ReactPointerEvent<HTMLCanvasElement>) {
    const overlay = overlayCanvasRef.current;
    if (!overlay) return;

    if (rectDragRef.current) {
      const point = toCanvasCoords(e, overlay);
      const drag = rectDragRef.current;
      const dx = point.x - drag.start.x;
      const dy = point.y - drag.start.y;
      if (drag.mode === "new") {
        rectRef.current = {
          x: Math.min(drag.start.x, point.x),
          y: Math.min(drag.start.y, point.y),
          width: Math.abs(dx),
          height: Math.abs(dy),
        };
      } else if (drag.mode === "move") {
        rectRef.current = { ...drag.startRect, x: drag.startRect.x + dx, y: drag.startRect.y + dy };
      } else {
        rectRef.current = resizeRect(drag.startRect, drag.handle, dx, dy);
      }
      redrawOverlay();
      syncRectSize();
      return;
    }

    if (!drawingRef.current || generating) return;
    const point = toCanvasCoords(e, overlay);
    strokesRef.current[strokesRef.current.length - 1].points.push(point);
    redrawOverlay();
  }

  function handlePointerUp() {
    if (rectDragRef.current) {
      rectDragRef.current = null;
      const r = rectRef.current;
      if (r && (r.width < 3 || r.height < 3)) {
        rectRef.current = null;
        redrawOverlay();
      }
      syncRectSize();
    }
    if (!drawingRef.current) return;
    drawingRef.current = false;
    setStrokeCount(strokesRef.current.length);
    setPaintCount(strokesRef.current.filter((s) => !s.erase).length);
  }

  function handleStagePointerDown(e: ReactPointerEvent<HTMLDivElement>) {
    if (effectiveTool !== "hand") return;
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
  function handleStagePointerUp() {
    panRef.current = null;
  }

  function handleUndoStroke() {
    strokesRef.current.pop();
    setStrokeCount(strokesRef.current.length);
    setPaintCount(strokesRef.current.filter((s) => !s.erase).length);
    redrawOverlay();
  }

  function handleClearSelection() {
    strokesRef.current = [];
    rectRef.current = null;
    setStrokeCount(0);
    setPaintCount(0);
    setRectSize(null);
    setInverted(false);
    redrawOverlay();
  }

  function computeSelectionBBox(): Rect {
    const whole = { x: 0, y: 0, width: dims?.width ?? 0, height: dims?.height ?? 0 };
    if (inverted) return whole;
    if (rectRef.current && !strokesRef.current.some((s) => !s.erase)) return rectRef.current;
    const adding = strokesRef.current.filter((s) => !s.erase);
    if (adding.length > 0 || rectRef.current) {
      let minX = rectRef.current?.x ?? Infinity;
      let minY = rectRef.current?.y ?? Infinity;
      let maxX = rectRef.current ? rectRef.current.x + rectRef.current.width : -Infinity;
      let maxY = rectRef.current ? rectRef.current.y + rectRef.current.height : -Infinity;
      for (const stroke of adding) {
        const r = stroke.brushSize / 2;
        for (const p of stroke.points) {
          minX = Math.min(minX, p.x - r);
          minY = Math.min(minY, p.y - r);
          maxX = Math.max(maxX, p.x + r);
          maxY = Math.max(maxY, p.y + r);
        }
      }
      return { x: minX, y: minY, width: maxX - minX, height: maxY - minY };
    }
    return whole;
  }

  function buildMaskDataUrl(): string | null {
    // No selection -> an all-transparent mask, which the backend treats as "no bounding
    // box" and falls back to the whole image, so a prompt alone is enough to generate.
    if (!dims) return null;
    const sel = buildSelection();
    return sel ? sel.toDataURL("image/png") : null;
  }

  function pushHistory(entry: HistoryEntry) {
    setHistory((prev) => [...prev.slice(0, historyIndex + 1), entry]);
    setHistoryIndex((i) => i + 1);
  }

  function applyVariation(variation: api.InpaintVariation, kind: "fill" | "sticker", usedPrompt: string) {
    pushHistory({
      imageLink: variation.image_link,
      imageUrl: api.imageUrl(variation.image_url),
      label: `${kind === "fill" ? "Blend" : "Sticker"}: ${usedPrompt}`,
      kind,
      at: new Date(),
    });
    setPending(null);
  }

  async function handleGenerate(promptOverride?: string) {
    const text = (promptOverride ?? prompt).trim();
    if (!text) {
      notify.warning({
        title: "Describe the change first",
        message: "Type what should appear - in the area you selected, or across the whole image if nothing's selected.",
      });
      return;
    }
    const maskDataUrl = buildMaskDataUrl();
    if (!maskDataUrl) return; // image not loaded yet
    const bbox = computeSelectionBBox();
    const mode = editMode;
    setGenerating(true);
    setPending(null);
    try {
      const result = await api.inpaintImage(
        token,
        postId,
        currentImageLink,
        text,
        maskDataUrl,
        mode,
        mode === "fill" ? variationCount : undefined,
      );
      if (result.mode === "fill" && result.variations.length > 0) {
        // Always let the user pick (or discard) in fill mode, even with a single result.
        setPending({ variations: result.variations, index: 0, prompt: text, bbox });
      } else if (result.variations[0]) {
        applyVariation(result.variations[0], "sticker", text);
        notify.success({
          title: "Updated",
          message: "Keep editing another area, or save this as a new version.",
        });
      }
    } catch (err) {
      notify.error({
        title: "Could not edit this area",
        message: err instanceof ApiError ? err.message : "Please try again.",
      });
    } finally {
      setGenerating(false);
    }
  }

  function keepVariation() {
    if (!pending) return;
    applyVariation(pending.variations[pending.index], "fill", pending.prompt);
  }

  function stepVariation(delta: number) {
    setPending((p) => (p ? { ...p, index: (p.index + delta + p.variations.length) % p.variations.length } : p));
  }

  function editPrompt() {
    if (!pending) return;
    setPrompt(pending.prompt);
    setPending(null);
    requestAnimationFrame(() => promptRef.current?.focus());
  }

  function applyPrompt(text: string, mode: EditMode) {
    setEditMode(mode);
    setPrompt(text);
    requestAnimationFrame(() => {
      promptRef.current?.focus();
      promptRef.current?.setSelectionRange(text.length, text.length);
    });
  }

  function discardAll() {
    setHistory((prev) => prev.slice(0, 1));
    setHistoryIndex(0);
    setPending(null);
    setConfirmDiscard(false);
  }

  const unsaved = historyIndex;
  const hasEdits = currentImageLink !== initialImageLink;
  const hasSelection = paintCount > 0 || !!rectSize;
  const canUndoHistory = historyIndex > 0 && !pending && !generating;
  const canRedoHistory = historyIndex < history.length - 1 && !pending && !generating;
  const busy = generating || !!pending;

  // ---- Keyboard ----
  useEffect(() => {
    if (!active) return;
    function onKeyDown(e: KeyboardEvent) {
      if (isTyping(e)) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && e.key.toLowerCase() === "z") {
        e.preventDefault();
        if (e.shiftKey) {
          if (canRedoHistory) setHistoryIndex((i) => i + 1);
        } else if (canUndoHistory) setHistoryIndex((i) => i - 1);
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
        return;
      }
      if (e.key === " ") {
        e.preventDefault();
        if (!e.repeat) setSpaceHeld(true);
        return;
      }
      if (e.key === "?") {
        setShowShortcuts(true);
        return;
      }
      if (pending) {
        if (e.key === "ArrowRight") stepVariation(1);
        else if (e.key === "ArrowLeft") stepVariation(-1);
        else if (e.key === "Enter") keepVariation();
        else if (e.key === "Escape") setPending(null);
        return;
      }
      if (e.key === "Escape") {
        handleClearSelection();
        return;
      }
      const toolKeys: Record<string, Tool> = { v: "move", b: "brush", m: "rect", e: "eraser", h: "hand" };
      const k = e.key.toLowerCase();
      if (toolKeys[k] && !generating) setTool(toolKeys[k]);
      else if (k === "t" && layersAvailable) onOpenLayers();
      else if (k === "i") focusAssets();
      else if (e.key === "[") setBrushSize((s) => Math.max(15, s - 10));
      else if (e.key === "]") setBrushSize((s) => Math.min(200, s + 10));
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

  function focusAssets() {
    setEditMode("sticker");
    assetsRef.current?.scrollIntoView({ behavior: "smooth", block: "center" });
    assetsRef.current?.querySelector<HTMLButtonElement>("button")?.focus();
  }

  const partnerAsset = assets.find((a) => /partner|badge/i.test(`${a.name} ${a.asset_type}`));
  const quickPrompts: { label: string; prompt: string; mode: EditMode }[] = [
    { label: "Add a CTA button", prompt: "Add a call-to-action button that says “Book a demo”, in the image's style", mode: "fill" },
    {
      label: "Add partner badge",
      prompt: partnerAsset ? `Add the ${partnerAsset.name}` : "Add a partner badge",
      mode: "sticker",
    },
    { label: "Remove text", prompt: "Remove the text here and fill the space with the surrounding background", mode: "fill" },
    { label: "Match brand colours", prompt: "Recolour this area to match the colours used in the rest of the image", mode: "fill" },
  ];

  const tools: RailTool[] = [
    { id: "move", label: "Move selection", shortcut: "V", icon: IconPointer, disabled: busy },
    { id: "brush", label: "Brush", shortcut: "B", icon: IconBrush, disabled: busy },
    { id: "rect", label: "Select area", shortcut: "M", icon: IconMarquee2, disabled: busy },
    { id: "eraser", label: "Eraser", shortcut: "E", icon: IconEraser, disabled: busy },
    { id: "hand", label: "Hand", shortcut: "H", icon: IconHandStop },
  ];
  const extraTools: RailTool[] = [
    {
      id: "text",
      label: "Edit text (Layers)",
      shortcut: "T",
      icon: IconTypography,
      disabled: !layersAvailable,
      disabledReason: "Text can be edited only on images with layers",
      action: onOpenLayers,
    },
    { id: "image", label: "Add image (brand asset)", shortcut: "I", icon: IconPhotoPlus, action: focusAssets },
  ];

  const selectionText = inverted
    ? "Everything outside the selection"
    : rectSize && paintCount === 0
      ? `Area ${rectSize.w} × ${rectSize.h} px`
      : hasSelection
        ? "Selected area"
        : "Whole image";

  const toolbar = (() => {
    const clearBtn = (
      <Button
        variant="subtle"
        leftSection={<IconEraser size={16} stroke={1.75} aria-hidden="true" />}
        onClick={handleClearSelection}
        disabled={!hasSelection || busy}
      >
        Clear
      </Button>
    );
    const invertBtn = (
      <Button
        variant="subtle"
        leftSection={<IconSwitchHorizontal size={16} stroke={1.75} aria-hidden="true" />}
        onClick={() => setInverted((v) => !v)}
        disabled={!hasSelection || busy}
        aria-pressed={inverted}
        data-active={inverted || undefined}
      >
        Invert
      </Button>
    );
    const sizeSlider = (label: string) => (
      <div className="ui-cv-toolbar-field">
        <span className="ui-cv-toolbar-label">{label}</span>
        <Slider
          className="ui-cv-toolbar-slider"
          value={brushSize}
          onChange={setBrushSize}
          min={15}
          max={200}
          step={5}
          label={null}
          disabled={busy}
          aria-label={`${label} size`}
        />
        <span className="ui-cv-toolbar-value">{brushSize} px</span>
      </div>
    );
    switch (effectiveTool) {
      case "rect":
        return (
          <>
            <span className="ui-cv-toolbar-tool">
              <IconMarquee2 size={18} stroke={1.75} aria-hidden="true" />
              Select area
            </span>
            <span className="ui-cv-chip">{rectSize ? `${rectSize.w} × ${rectSize.h} px` : "Drag on the image"}</span>
            <span className="ui-cv-toolbar-sep" aria-hidden="true" />
            {invertBtn}
            {clearBtn}
          </>
        );
      case "brush":
        return (
          <>
            <span className="ui-cv-toolbar-tool">
              <IconBrush size={18} stroke={1.75} aria-hidden="true" />
              Brush
            </span>
            {sizeSlider("Size")}
            <span className="ui-cv-toolbar-sep" aria-hidden="true" />
            <Button
              variant="subtle"
              leftSection={<IconArrowBackUp size={16} stroke={1.75} aria-hidden="true" />}
              onClick={handleUndoStroke}
              disabled={strokeCount === 0 || busy}
            >
              Undo stroke
            </Button>
            {invertBtn}
            {clearBtn}
          </>
        );
      case "eraser":
        return (
          <>
            <span className="ui-cv-toolbar-tool">
              <IconEraser size={18} stroke={1.75} aria-hidden="true" />
              Eraser
            </span>
            {sizeSlider("Size")}
            <span className="ui-cv-toolbar-sep" aria-hidden="true" />
            {clearBtn}
          </>
        );
      case "move":
        return (
          <>
            <span className="ui-cv-toolbar-tool">
              <IconPointer size={18} stroke={1.75} aria-hidden="true" />
              Move
            </span>
            <span className="ui-cv-toolbar-hint">Drag the selected area to move it, or a handle to resize it.</span>
            {clearBtn}
          </>
        );
      default:
        return (
          <>
            <span className="ui-cv-toolbar-tool">
              <IconHandStop size={18} stroke={1.75} aria-hidden="true" />
              Hand
            </span>
            <span className="ui-cv-toolbar-hint">Drag to move around the picture. Zoom with Ctrl + scroll.</span>
          </>
        );
    }
  })();

  const pendingVariation = pending ? pending.variations[pending.index] : null;
  const visibleHistory = showAllHistory ? history : history.slice(-5);
  const historyOffset = history.length - visibleHistory.length;
  const ext = fileKind(currentImageLink);

  return (
    <div className="ui-cv">
      <CanvasTopBar
        meta={meta}
        unsaved={unsaved}
        canUndo={canUndoHistory}
        canRedo={canRedoHistory}
        onUndo={() => setHistoryIndex((i) => Math.max(0, i - 1))}
        onRedo={() => setHistoryIndex((i) => Math.min(history.length - 1, i + 1))}
        compare={compareOn}
        onCompareToggle={() => setCompareToggle((v) => !v)}
        compareDisabled={!hasEdits && !pending}
        onDiscard={() => setConfirmDiscard(true)}
        onSave={() => onApply(currentImageLink, currentImageUrl)}
        saveDisabled={!hasEdits || busy}
        saving={saving}
        onClose={() => onClose(unsaved > 0 || !!pending)}
      />

      <div className="ui-cv-main">
        <ToolRail
          tools={tools}
          extra={extraTools}
          active={effectiveTool}
          onSelect={(id) => setTool(id as Tool)}
          onShortcuts={() => setShowShortcuts(true)}
        />

        <div className="ui-cv-stage">
          <div
            ref={stageRef}
            className="ui-cv-scroll"
            data-tool={effectiveTool}
            onPointerDown={handleStagePointerDown}
            onPointerMove={handleStagePointerMove}
            onPointerUp={handleStagePointerUp}
            onPointerCancel={handleStagePointerUp}
            onWheel={(e) => {
              if (!e.ctrlKey) return;
              e.preventDefault();
              if (e.deltaY < 0) zoomIn();
              else zoomOut();
            }}
          >
            <div className="ui-cv-scroll-inner">
              <div
                className="ui-cv-art"
                style={dims ? { width: dims.width * zoom, height: dims.height * zoom } : undefined}
              >
                {dims && (
                  <span className="ui-cv-art-label">
                    {dims.width} × {dims.height} · {aspectName(dims.width, dims.height)}
                  </span>
                )}
                <div className="ui-cv-art-clip">
                  <canvas ref={baseCanvasRef} className="ui-cv-canvas" />
                  {pendingVariation && !compareOn && (
                    <img className="ui-cv-layer-img" src={api.imageUrl(pendingVariation.image_url)} alt="" />
                  )}
                  {compareOn && <img className="ui-cv-layer-img" src={history[0].imageUrl} alt="" />}
                  <canvas
                    ref={overlayCanvasRef}
                    className="ui-cv-canvas ui-cv-overlay"
                    data-tool={effectiveTool}
                    data-hidden={compareOn || undefined}
                    data-locked={pending || generating ? true : undefined}
                    onPointerDown={handlePointerDown}
                    onPointerMove={handlePointerMove}
                    onPointerUp={handlePointerUp}
                    onPointerCancel={handlePointerUp}
                  />
                  {cropGuide && dims && (
                    <span
                      className="ui-cv-crop-guide"
                      style={{ height: `${Math.min(100, (dims.width / 1.91 / dims.height) * 100)}%` }}
                    >
                      <span className="ui-cv-crop-guide-label">Landscape crop · 1.91:1</span>
                    </span>
                  )}
                  {generating && (
                    <div className="ui-cv-working" role="status">
                      <Loader size="md" color="var(--on-dark-primary)" />
                      <span>
                        {editMode === "fill"
                          ? `Generating ${variationCount} ${variationCount === 1 ? "variation" : "variations"}…`
                          : "Adding the sticker…"}
                      </span>
                    </div>
                  )}
                </div>
                {compareOn && <span className="ui-cv-tag ui-cv-tag-tl">Original · version {versionNumber}</span>}
                {pending && dims && !compareOn && (
                  <span
                    className="ui-cv-tag"
                    style={{
                      left: `${(pending.bbox.x / dims.width) * 100}%`,
                      top: `${(pending.bbox.y / dims.height) * 100}%`,
                    }}
                  >
                    <IconEye size={14} stroke={1.75} aria-hidden="true" />
                    Preview · variation {pending.index + 1}
                  </span>
                )}
              </div>
            </div>
          </div>

          <div className="ui-cv-toolbar" role="toolbar" aria-label="Tool options">
            {toolbar}
          </div>

          <div className="ui-cv-composer" aria-label="Prompt">
            {pending ? (
              <>
                <div className="ui-cv-composer-row">
                  <IconSparkles size={20} stroke={1.75} className="ui-cv-sparkle" aria-hidden="true" />
                  <p className="ui-cv-composer-quote" title={pending.prompt}>
                    “{pending.prompt}”
                  </p>
                  <button type="button" className="ui-cv-link" onClick={editPrompt}>
                    Edit prompt
                  </button>
                </div>
                <div className="ui-cv-composer-row ui-cv-composer-actions">
                  <div className="ui-cv-stepper" aria-live="polite">
                    <button
                      type="button"
                      className="ui-cv-stepper-btn"
                      aria-label="Previous variation"
                      onClick={() => stepVariation(-1)}
                      disabled={pending.variations.length < 2}
                    >
                      <IconChevronLeft size={18} stroke={1.75} aria-hidden="true" />
                    </button>
                    <span>
                      <strong>Variation {pending.index + 1}</strong> of {pending.variations.length}
                    </span>
                    <button
                      type="button"
                      className="ui-cv-stepper-btn"
                      aria-label="Next variation"
                      onClick={() => stepVariation(1)}
                      disabled={pending.variations.length < 2}
                    >
                      <IconChevronRight size={18} stroke={1.75} aria-hidden="true" />
                    </button>
                  </div>
                  <span className="ui-cv-composer-spacer" />
                  <Button
                    variant="subtle"
                    leftSection={<IconTrash size={18} stroke={1.75} aria-hidden="true" />}
                    onClick={() => setPending(null)}
                  >
                    Discard
                  </Button>
                  <Button
                    variant="default"
                    leftSection={<IconRefresh size={18} stroke={1.75} aria-hidden="true" />}
                    onClick={() => handleGenerate(pending.prompt)}
                  >
                    Regenerate
                  </Button>
                  <Button leftSection={<IconCheck size={18} stroke={1.75} aria-hidden="true" />} onClick={keepVariation}>
                    Keep variation
                  </Button>
                </div>
              </>
            ) : (
              <>
                <div className="ui-cv-composer-row">
                  <IconSparkles size={20} stroke={1.75} className="ui-cv-sparkle" aria-hidden="true" />
                  <textarea
                    ref={promptRef}
                    className="ui-cv-prompt"
                    rows={1}
                    value={prompt}
                    disabled={generating}
                    placeholder="Describe the change, e.g. “Add a ‘Book a demo’ button”"
                    aria-label="Describe the change"
                    onChange={(e) => setPrompt(e.currentTarget.value)}
                    onKeyDown={(e) => {
                      if (e.key === "Enter" && !e.shiftKey) {
                        e.preventDefault();
                        if (prompt.trim() && !generating) handleGenerate();
                      }
                    }}
                  />
                </div>
                <div className="ui-cv-composer-row ui-cv-composer-actions">
                  <span className="ui-cv-composer-meta">
                    {editMode === "fill" ? "Blend into image" : "Add as sticker"} · {selectionText}
                  </span>
                  <span className="ui-cv-composer-spacer" />
                  {editMode === "fill" && (
                    <div className="ui-cv-toolbar-field">
                      <span className="ui-cv-toolbar-label" id="variation-count-label">
                        Variations
                      </span>
                      <SegmentedControl
                        size="sm"
                        value={String(variationCount)}
                        onChange={(v) => setVariationCount(Number(v))}
                        data={["1", "2", "3"]}
                        disabled={generating}
                        aria-labelledby="variation-count-label"
                      />
                    </div>
                  )}
                  <Button
                    leftSection={<IconWand size={18} stroke={1.75} aria-hidden="true" />}
                    onClick={() => handleGenerate()}
                    loading={generating}
                    disabled={!prompt.trim()}
                  >
                    Generate
                  </Button>
                </div>
              </>
            )}
          </div>
        </div>

        <aside className="ui-cv-panel" aria-label="Edit options">
          {tabs}
          <div className="ui-cv-panel-body">
            <PanelSection
              title="Edit mode"
              action={
                <Tooltip
                  multiline
                  w={280}
                  position="left"
                  label="Select an area with the brush or Select area tool to change just that spot; everything outside stays exactly as it is. With nothing selected, the change applies to the whole image."
                >
                  <span className="ui-cv-info" tabIndex={0} aria-label="About edit modes">
                    <IconInfoCircle size={18} stroke={1.75} aria-hidden="true" />
                  </span>
                </Tooltip>
              }
            >
              <SegmentedControl
                fullWidth
                value={editMode}
                onChange={(v) => setEditMode(v as EditMode)}
                disabled={busy}
                className="ui-cv-mode"
                data={[
                  {
                    value: "fill",
                    label: (
                      <span className="ui-segment-label">
                        <IconWand size={18} stroke={1.75} aria-hidden="true" />
                        Blend into image
                      </span>
                    ),
                  },
                  {
                    value: "sticker",
                    label: (
                      <span className="ui-segment-label">
                        <IconSquarePlus size={18} stroke={1.75} aria-hidden="true" />
                        Add as sticker
                      </span>
                    ),
                  },
                ]}
              />
              <p className="ui-cv-note">
                {editMode === "fill"
                  ? "Fills the selected area and blends it with the picture around it. With nothing selected, the edit applies to the whole image."
                  : "Adds a separate element on top, such as a badge or logo. Name a brand asset to place that exact file."}
              </p>
            </PanelSection>

            <PanelSection title="Quick prompts">
              <div className="ui-cv-prompt-chips">
                {quickPrompts.map((q) => (
                  <button
                    key={q.label}
                    type="button"
                    className="ui-cv-prompt-chip"
                    disabled={busy}
                    onClick={() => applyPrompt(q.prompt, q.mode)}
                  >
                    <IconSparkles size={16} stroke={1.75} aria-hidden="true" />
                    {q.label}
                  </button>
                ))}
              </div>
            </PanelSection>

            <PanelSection
              title="Brand assets"
              action={
                <button type="button" className="ui-cv-link" onClick={() => window.open("/assets", "_blank")}>
                  Manage
                </button>
              }
            >
              <div className="ui-cv-assets" ref={assetsRef}>
                {assets.slice(0, 5).map((a) => (
                  <button
                    key={a.id}
                    type="button"
                    className="ui-cv-asset"
                    disabled={busy}
                    onClick={() => applyPrompt(`Add the ${a.name}`, "sticker")}
                    title={a.description || a.name}
                  >
                    <span className="ui-cv-asset-thumb">
                      <img src={api.imageUrl(a.file_url)} alt="" draggable={false} />
                    </span>
                    <span className="ui-cv-asset-name">{a.name}</span>
                  </button>
                ))}
                <button
                  type="button"
                  className="ui-cv-asset ui-cv-asset-upload"
                  onClick={() => window.open("/assets", "_blank")}
                >
                  <IconPhotoPlus size={22} stroke={1.75} aria-hidden="true" />
                  <span className="ui-cv-asset-name">Upload asset</span>
                </button>
              </div>
              <p className="ui-cv-note">
                Click an asset, select where it goes, then Generate. It is placed exactly as uploaded, never redrawn.
              </p>
            </PanelSection>

            <PanelSection
              title={
                <>
                  Variations
                  {pending && <span className="ui-cv-count">{pending.variations.length}</span>}
                </>
              }
              action={
                pending && pending.variations.length > 1 ? (
                  <span className="ui-cv-section-hint">
                    Use
                    <Kbd>
                      <IconArrowLeft size={12} stroke={2} aria-label="Left arrow" />
                    </Kbd>
                    <Kbd>
                      <IconArrowRight size={12} stroke={2} aria-label="Right arrow" />
                    </Kbd>
                    to switch
                  </span>
                ) : undefined
              }
            >
              {pending && dims ? (
                <div className="ui-cv-variations" role="radiogroup" aria-label="Variations">
                  {pending.variations.map((v, i) => (
                    <button
                      key={`${i}-${v.image_link}`}
                      type="button"
                      role="radio"
                      aria-checked={i === pending.index}
                      aria-label={`Variation ${i + 1}`}
                      className="ui-cv-variation"
                      onClick={() => setPending((p) => (p ? { ...p, index: i } : p))}
                      onDoubleClick={keepVariation}
                    >
                      <VariationCrop src={api.imageUrl(v.image_url)} bbox={pending.bbox} dims={dims} />
                      <span className="ui-cv-variation-num">{i + 1}</span>
                      {i === pending.index && (
                        <IconSquareRoundedCheck size={20} stroke={1.75} className="ui-cv-variation-check" aria-hidden="true" />
                      )}
                    </button>
                  ))}
                </div>
              ) : (
                <p className="ui-cv-note">Blend results appear here to compare before you keep one.</p>
              )}
            </PanelSection>

            <PanelSection
              title="History"
              action={
                history.length > 5 ? (
                  <button type="button" className="ui-cv-link" onClick={() => setShowAllHistory((v) => !v)}>
                    {showAllHistory ? "Show less" : "Show all"}
                  </button>
                ) : undefined
              }
            >
              <ol className="ui-cv-history">
                {visibleHistory.map((h, j) => {
                  const i = j + historyOffset;
                  const HIcon = h.kind === "original" ? IconPhoto : h.kind === "fill" ? IconWand : IconSquarePlus;
                  return (
                    <li key={h.imageLink + i}>
                      <button
                        type="button"
                        className="ui-cv-history-row"
                        data-current={i === historyIndex || undefined}
                        data-undone={i > historyIndex || undefined}
                        disabled={busy}
                        onClick={() => setHistoryIndex(i)}
                        aria-current={i === historyIndex ? "step" : undefined}
                      >
                        <span className="ui-cv-history-icon">
                          <HIcon size={16} stroke={1.75} aria-hidden="true" />
                        </span>
                        <span className="ui-cv-history-label" title={h.label}>
                          {h.label}
                        </span>
                        <span className="ui-cv-history-time">{formatTime(h.at)}</span>
                      </button>
                    </li>
                  );
                })}
                {pending && (
                  <li>
                    <div className="ui-cv-history-row" data-preview>
                      <span className="ui-cv-history-icon">
                        <IconEye size={16} stroke={1.75} aria-hidden="true" />
                      </span>
                      <span className="ui-cv-history-label" title={pending.prompt}>
                        Preview: {pending.prompt}
                      </span>
                      <span className="ui-cv-history-state">Not kept yet</span>
                    </div>
                  </li>
                )}
              </ol>
            </PanelSection>
          </div>
        </aside>
      </div>

      <CanvasBottomBar
        zoom={zoom}
        onZoomIn={zoomIn}
        onZoomOut={zoomOut}
        onFit={fitToStage}
        info={dims ? `${dims.width} × ${dims.height} px · ${ext}` : "Loading image…"}
        cropGuide={cropGuide}
        onCropGuide={setCropGuide}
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
        Discard your {unsaved} {unsaved === 1 ? "edit" : "edits"} to this image? Version {versionNumber} isn't changed.
      </ConfirmDialog>
    </div>
  );
}
