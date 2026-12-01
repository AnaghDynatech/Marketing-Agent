import { useEffect, useRef, useState } from "react";
import {
  Stack,
  Group,
  Text,
  Slider,
  Button,
  Textarea,
  Alert,
  Box,
  Loader,
  Divider,
  ScrollArea,
  SegmentedControl,
  ActionIcon,
} from "@mantine/core";
import {
  IconInfoCircle,
  IconArrowBackUp,
  IconArrowForwardUp,
  IconEraser,
  IconWand,
  IconCheck,
  IconBrush,
  IconCrop,
  IconX,
  IconHistory,
} from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import * as api from "../api";
import { ApiError } from "../api";

interface Point {
  x: number;
  y: number;
}

interface Stroke {
  points: Point[];
  brushSize: number;
}

interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

type Tool = "brush" | "rect";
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
}

interface Props {
  token: string;
  postId: number;
  initialImageUrl: string;
  initialImageLink: string;
  onApply: (imageLink: string, imageUrl: string) => void;
  onClose: () => void;
}

// Brush strokes and the capture-area rectangle mark the user's selection -
// opaque = selected, this app's own convention everywhere (the backend
// inverts it for fill mode's real images.edit call, see
// compositor.invert_selection_mask).
const STROKE_COLOR = "rgba(124, 58, 237, 0.45)";

function toCanvasCoords(
  e: { clientX: number; clientY: number },
  canvas: HTMLCanvasElement,
): Point {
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

// The canvas + tool panel for AI inpainting - used full-page by
// CanvasEditPage so there's room to grow (more tools are expected to land
// in the side panel over time), not in a cramped modal.
export default function ImageInpaintEditor({
  token,
  postId,
  initialImageUrl,
  initialImageLink,
  onApply,
  onClose,
}: Props) {
  const baseCanvasRef = useRef<HTMLCanvasElement>(null);
  const overlayCanvasRef = useRef<HTMLCanvasElement>(null);
  const strokesRef = useRef<Stroke[]>([]);
  const drawingRef = useRef(false);
  const rectRef = useRef<Rect | null>(null);
  const rectDragRef = useRef<RectDrag | null>(null);

  // Per-post generated-image history - every successful Generate (fill or
  // sticker) adds an entry here; earlier entries (and their files) stay
  // reachable via Undo/Redo, separate from undoing a drawn stroke/rect.
  const [history, setHistory] = useState<HistoryEntry[]>([
    { imageLink: initialImageLink, imageUrl: initialImageUrl },
  ]);
  const [historyIndex, setHistoryIndex] = useState(0);
  const currentImageLink = history[historyIndex].imageLink;
  const currentImageUrl = history[historyIndex].imageUrl;

  const [dims, setDims] = useState<{ width: number; height: number } | null>(null);
  const [tool, setTool] = useState<Tool>("brush");
  const [editMode, setEditMode] = useState<EditMode>("fill");
  const [brushSize, setBrushSize] = useState(60);
  const [variationCount, setVariationCount] = useState(2);
  const [prompt, setPrompt] = useState("");
  const [generating, setGenerating] = useState(false);
  const [strokeCount, setStrokeCount] = useState(0);
  const [hasRect, setHasRect] = useState(false);

  // Fill mode's pending choices - shown as thumbnails over the selection;
  // the user picks one (adds it to history) or discards all (nothing
  // changes). Sticker mode skips this - its single result applies directly.
  const [pendingVariations, setPendingVariations] = useState<api.InpaintVariation[] | null>(null);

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
      setHasRect(false);
      setPendingVariations(null);
    };
    img.src = currentImageUrl;
  }, [currentImageUrl]);

  function redrawOverlay() {
    const overlay = overlayCanvasRef.current;
    if (!overlay || !dims) return;
    const ctx = overlay.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, overlay.width, overlay.height);

    ctx.fillStyle = STROKE_COLOR;
    for (const stroke of strokesRef.current) {
      for (const p of stroke.points) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, stroke.brushSize / 2, 0, Math.PI * 2);
        ctx.fill();
      }
    }

    const r = rectRef.current;
    if (r) {
      ctx.save();
      ctx.fillStyle = STROKE_COLOR;
      ctx.fillRect(r.x, r.y, r.width, r.height);
      ctx.setLineDash([10, 6]);
      ctx.lineWidth = 2;
      ctx.strokeStyle = "#ffffff";
      ctx.strokeRect(r.x, r.y, r.width, r.height);
      ctx.setLineDash([]);

      const handleRadius = Math.max(5, dims.width * 0.008);
      ctx.fillStyle = "#ffffff";
      ctx.strokeStyle = "rgba(124, 58, 237, 0.9)";
      ctx.lineWidth = 2;
      const positions = handlePositions(r);
      for (const name of HANDLES) {
        const p = positions[name];
        ctx.beginPath();
        ctx.arc(p.x, p.y, handleRadius, 0, Math.PI * 2);
        ctx.fill();
        ctx.stroke();
      }
      ctx.restore();
    }
  }

  function handlePointerDown(e: React.PointerEvent<HTMLCanvasElement>) {
    const overlay = overlayCanvasRef.current;
    if (!overlay || generating || !dims) return;
    overlay.setPointerCapture(e.pointerId);
    const point = toCanvasCoords(e, overlay);

    if (tool === "rect") {
      const handleRadius = Math.max(8, dims.width * 0.015);
      const existing = rectRef.current;
      if (existing) {
        const handle = hitHandle(point, existing, handleRadius);
        if (handle) {
          rectDragRef.current = { mode: "resize", start: point, startRect: existing, handle };
          return;
        }
        if (pointInRect(point, existing)) {
          rectDragRef.current = { mode: "move", start: point, startRect: existing };
          return;
        }
      }
      rectDragRef.current = { mode: "new", start: point };
      rectRef.current = { x: point.x, y: point.y, width: 0, height: 0 };
      setHasRect(true);
      redrawOverlay();
      return;
    }

    drawingRef.current = true;
    strokesRef.current.push({ points: [point], brushSize });
    redrawOverlay();
  }

  function handlePointerMove(e: React.PointerEvent<HTMLCanvasElement>) {
    const overlay = overlayCanvasRef.current;
    if (!overlay) return;

    if (tool === "rect" && rectDragRef.current) {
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
      return;
    }

    if (!drawingRef.current || generating) return;
    const point = toCanvasCoords(e, overlay);
    const stroke = strokesRef.current[strokesRef.current.length - 1];
    stroke.points.push(point);
    redrawOverlay();
  }

  function handlePointerUp() {
    rectDragRef.current = null;
    if (!drawingRef.current) return;
    drawingRef.current = false;
    setStrokeCount(strokesRef.current.length);
  }

  function handleUndoStroke() {
    if (tool === "rect") {
      rectRef.current = null;
      setHasRect(false);
    } else {
      strokesRef.current.pop();
      setStrokeCount(strokesRef.current.length);
    }
    redrawOverlay();
  }

  function handleClearSelection() {
    strokesRef.current = [];
    rectRef.current = null;
    setStrokeCount(0);
    setHasRect(false);
    redrawOverlay();
  }

  function computeSelectionBBox(): Rect {
    if (rectRef.current) return rectRef.current;
    if (strokesRef.current.length > 0) {
      let minX = Infinity;
      let minY = Infinity;
      let maxX = -Infinity;
      let maxY = -Infinity;
      for (const stroke of strokesRef.current) {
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
    return { x: 0, y: 0, width: dims?.width ?? 0, height: dims?.height ?? 0 };
  }

  function buildMaskDataUrl(): string | null {
    // No selection drawn -> an all-transparent mask, which the backend
    // already treats as "no bounding box" and falls back to the whole
    // image - so a prompt alone is enough to generate, no area required.
    if (!dims) return null;
    const maskCanvas = document.createElement("canvas");
    maskCanvas.width = dims.width;
    maskCanvas.height = dims.height;
    const ctx = maskCanvas.getContext("2d");
    if (!ctx) return null;
    ctx.fillStyle = "#ffffff";
    for (const stroke of strokesRef.current) {
      for (const p of stroke.points) {
        ctx.beginPath();
        ctx.arc(p.x, p.y, stroke.brushSize / 2, 0, Math.PI * 2);
        ctx.fill();
      }
    }
    if (rectRef.current) {
      const r = rectRef.current;
      ctx.fillRect(r.x, r.y, r.width, r.height);
    }
    return maskCanvas.toDataURL("image/png");
  }

  function pushHistory(entry: HistoryEntry) {
    setHistory((prev) => [...prev.slice(0, historyIndex + 1), entry]);
    setHistoryIndex((i) => i + 1);
  }

  function applyVariation(variation: api.InpaintVariation) {
    pushHistory({ imageLink: variation.image_link, imageUrl: api.imageUrl(variation.image_url) });
    setPendingVariations(null);
  }

  async function handleGenerate() {
    if (!prompt.trim()) {
      notifications.show({
        title: "Describe the change first",
        message: "Type what should appear - in the area you selected, or across the whole image if nothing's selected.",
        color: "yellow",
      });
      return;
    }
    const maskDataUrl = buildMaskDataUrl();
    if (!maskDataUrl) return; // image not loaded yet
    setGenerating(true);
    setPendingVariations(null);
    try {
      const result = await api.inpaintImage(
        token,
        postId,
        currentImageLink,
        prompt.trim(),
        maskDataUrl,
        editMode,
        editMode === "fill" ? variationCount : undefined,
      );
      if (result.mode === "fill" && result.variations.length > 0) {
        // Always let the user pick (or discard) in fill mode, even with a
        // single result - shown as thumbnail(s) over the selection.
        setPendingVariations(result.variations);
        notifications.show({
          title: "Pick a result",
          message: "Choose a variation over the selected area, or discard it.",
          color: "blue",
        });
      } else if (result.variations[0]) {
        applyVariation(result.variations[0]);
        notifications.show({
          title: "Updated",
          message: "Keep editing another area, or use this image.",
          color: "green",
        });
      }
    } catch (err) {
      notifications.show({
        title: "Could not edit this area",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setGenerating(false);
    }
  }

  const hasEdits = currentImageLink !== initialImageLink;
  const hasSelection = strokeCount > 0 || hasRect;
  const canUndoHistory = historyIndex > 0;
  const canRedoHistory = historyIndex < history.length - 1;
  const selectionBBox = dims ? computeSelectionBBox() : null;

  return (
    <Group align="stretch" gap={0} h="100%" wrap="nowrap">
      <Box
        style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", overflow: "auto" }}
        p="lg"
      >
        <Box
          pos="relative"
          style={{
            lineHeight: 0,
            border: "1px solid var(--mantine-color-dark-4)",
            borderRadius: 8,
            overflow: "hidden",
            maxWidth: "100%",
            maxHeight: "100%",
          }}
        >
          <canvas ref={baseCanvasRef} style={{ maxWidth: "100%", maxHeight: "calc(100vh - 160px)", display: "block" }} />
          <canvas
            ref={overlayCanvasRef}
            style={{
              width: "100%",
              height: "100%",
              display: "block",
              position: "absolute",
              inset: 0,
              cursor: generating ? "wait" : "crosshair",
              touchAction: "none",
            }}
            onPointerDown={handlePointerDown}
            onPointerMove={handlePointerMove}
            onPointerUp={handlePointerUp}
            onPointerLeave={handlePointerUp}
          />
          {generating && (
            <Box
              pos="absolute"
              inset={0}
              style={{
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                background: "rgba(0,0,0,0.45)",
              }}
            >
              <Loader color="violet" />
            </Box>
          )}
          {pendingVariations && dims && selectionBBox && (
            <Box
              pos="absolute"
              style={{
                left: `${(selectionBBox.x / dims.width) * 100}%`,
                top: `${(selectionBBox.y / dims.height) * 100}%`,
                width: `${Math.max(1, (selectionBBox.width / dims.width) * 100)}%`,
                height: `${Math.max(1, (selectionBBox.height / dims.height) * 100)}%`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                gap: 8,
                padding: 8,
                background: "rgba(0,0,0,0.55)",
                borderRadius: 6,
                flexWrap: "wrap",
              }}
            >
              {pendingVariations.map((v, i) => (
                <Box
                  key={v.image_link}
                  onClick={() => applyVariation(v)}
                  style={{
                    cursor: "pointer",
                    border: "2px solid white",
                    borderRadius: 4,
                    overflow: "hidden",
                    width: 84,
                    height: 84,
                    flexShrink: 0,
                  }}
                  title={`Use variation ${i + 1}`}
                >
                  <img
                    src={api.imageUrl(v.image_url)}
                    style={{ width: "100%", height: "100%", objectFit: "cover" }}
                    draggable={false}
                  />
                </Box>
              ))}
              <ActionIcon
                size="lg"
                color="red"
                variant="filled"
                radius="xl"
                onClick={() => setPendingVariations(null)}
                title="Discard all"
              >
                <IconX size={18} />
              </ActionIcon>
            </Box>
          )}
        </Box>
      </Box>

      <Divider orientation="vertical" />

      <ScrollArea w={360} p="md" bg="var(--surface-subtle)">
        <Stack>
          <Alert icon={<IconInfoCircle size={16} />} color="violet" variant="light">
            Describe what should happen, then Generate - optionally brush or draw a capture-area
            rectangle first to target one specific spot (everything outside it stays exactly as it
            is); with nothing selected, it applies across the whole image. Name a brand asset (e.g.
            "add our Microsoft partner badge") to place that exact file instead of generating new
            pixels.
          </Alert>

          <Stack gap={4}>
            <Text size="sm" fw={500}>
              Edit mode
            </Text>
            <SegmentedControl
              value={editMode}
              onChange={(v) => setEditMode(v as EditMode)}
              fullWidth
              disabled={generating}
              data={[
                { value: "fill", label: "Fill area (blends into the image)" },
                { value: "sticker", label: "Add as separate sticker" },
              ]}
            />
          </Stack>

          {editMode === "fill" && (
            <Stack gap={4}>
              <Text size="sm" fw={500}>
                Variations to generate: {variationCount}
              </Text>
              <Slider value={variationCount} onChange={setVariationCount} min={1} max={3} step={1} marks={[{ value: 1 }, { value: 2 }, { value: 3 }]} disabled={generating} />
            </Stack>
          )}

          <SegmentedControl
            value={tool}
            onChange={(v) => setTool(v as Tool)}
            fullWidth
            disabled={generating}
            data={[
              {
                value: "brush",
                label: (
                  <Group gap={6} justify="center" wrap="nowrap">
                    <IconBrush size={14} />
                    <span>Brush</span>
                  </Group>
                ),
              },
              {
                value: "rect",
                label: (
                  <Group gap={6} justify="center" wrap="nowrap">
                    <IconCrop size={14} />
                    <span>Select area</span>
                  </Group>
                ),
              },
            ]}
          />

          {tool === "brush" && (
            <Stack gap={4}>
              <Text size="sm" fw={500}>
                Brush size
              </Text>
              <Slider value={brushSize} onChange={setBrushSize} min={15} max={200} step={5} disabled={generating} />
            </Stack>
          )}

          <Group grow>
            <Button
              variant="default"
              size="xs"
              leftSection={<IconArrowBackUp size={14} />}
              onClick={handleUndoStroke}
              disabled={(tool === "brush" ? strokeCount === 0 : !hasRect) || generating}
            >
              Undo stroke
            </Button>
            <Button
              variant="default"
              size="xs"
              leftSection={<IconEraser size={14} />}
              onClick={handleClearSelection}
              disabled={!hasSelection || generating}
            >
              Clear selection
            </Button>
          </Group>

          <Textarea
            label="What should appear?"
            placeholder="e.g. a small teddy bear"
            value={prompt}
            onChange={(e) => setPrompt(e.currentTarget.value)}
            autosize
            minRows={2}
            disabled={generating}
          />

          <Button
            leftSection={<IconWand size={16} />}
            onClick={handleGenerate}
            loading={generating}
            disabled={!prompt.trim()}
            fullWidth
          >
            Generate
          </Button>

          <Divider my="xs" label="Generated-image history" labelPosition="center" />

          <Group grow>
            <Button
              variant="default"
              size="xs"
              leftSection={<IconArrowBackUp size={14} />}
              onClick={() => setHistoryIndex((i) => Math.max(0, i - 1))}
              disabled={!canUndoHistory || generating}
            >
              Undo edit
            </Button>
            <Button
              variant="default"
              size="xs"
              leftSection={<IconArrowForwardUp size={14} />}
              onClick={() => setHistoryIndex((i) => Math.min(history.length - 1, i + 1))}
              disabled={!canRedoHistory || generating}
            >
              Redo edit
            </Button>
          </Group>
          {history.length > 1 && (
            <Group gap={4} justify="center">
              <IconHistory size={14} opacity={0.6} />
              <Text size="xs" c="dimmed" className="ui-tabular">
                Version {historyIndex + 1} of {history.length}
              </Text>
            </Group>
          )}

          <Divider my="xs" />

          <Button
            color="green"
            leftSection={<IconCheck size={16} />}
            disabled={!hasEdits || generating}
            onClick={() => onApply(currentImageLink, currentImageUrl)}
            fullWidth
          >
            Use this image
          </Button>
          <Button variant="default" onClick={onClose} fullWidth>
            {hasEdits ? "Discard and close" : "Close"}
          </Button>
        </Stack>
      </ScrollArea>
    </Group>
  );
}
