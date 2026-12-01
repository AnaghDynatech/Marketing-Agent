import { useRef, useState } from "react";
import { Stack, Group, Text, Button, Box, ScrollArea, ActionIcon, Divider, Alert } from "@mantine/core";
import {
  IconInfoCircle,
  IconTrash,
  IconArrowUp,
  IconArrowDown,
  IconRestore,
  IconCheck,
  IconTypography,
  IconPhoto,
} from "@tabler/icons-react";
import { notifications } from "@mantine/notifications";
import * as api from "../api";
import { ApiError } from "../api";
import type { ImageLayer } from "../api";

interface Props {
  token: string;
  postId: number;
  backgroundImageLink: string;
  backgroundImageUrl: string;
  initialLayers: ImageLayer[];
  onApply: (imageLink: string, imageUrl: string, layers: ImageLayer[]) => void;
  onClose: () => void;
}

const MIN_SIZE = 0.03;

function clamp(v: number, min: number, max: number): number {
  return Math.min(Math.max(v, min), Math.max(min, max));
}

type Corner = "nw" | "ne" | "sw" | "se";

function layerLabel(layer: ImageLayer): string {
  if (layer.type === "text") return "Headline text";
  if (layer.type === "logo") return "Logo";
  return layer.asset_link ? `Asset: ${layer.asset_link.split("_").slice(1).join("_") || layer.asset_link}` : "Asset";
}

// Plain draggable/resizable DOM overlays on top of the background image -
// not canvas pixels, because drag/resize/select/delete is far simpler with
// real elements than hit-testing a canvas. This IS the live preview (no
// backend call while interacting); "Render & use this image" is the only
// step that calls the server, to produce the pixel-exact final PNG.
export default function LayerEditor({
  token,
  postId,
  backgroundImageLink,
  backgroundImageUrl,
  initialLayers,
  onApply,
  onClose,
}: Props) {
  const containerRef = useRef<HTMLDivElement>(null);
  const [layers, setLayers] = useState<ImageLayer[]>(() => initialLayers.map((l) => ({ ...l })));
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [rendering, setRendering] = useState(false);

  function updateLayer(id: string, patch: Partial<ImageLayer>) {
    setLayers((prev) => prev.map((l) => (l.id === id ? { ...l, ...patch } : l)));
  }

  function handleDragStart(e: React.PointerEvent, layer: ImageLayer) {
    e.stopPropagation();
    e.preventDefault();
    const container = containerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const startX = e.clientX;
    const startY = e.clientY;
    const startLayerX = layer.x;
    const startLayerY = layer.y;
    setSelectedId(layer.id);

    function onMove(ev: PointerEvent) {
      const dx = (ev.clientX - startX) / rect.width;
      const dy = (ev.clientY - startY) / rect.height;
      updateLayer(layer.id, {
        x: clamp(startLayerX + dx, 0, 1 - layer.width),
        y: clamp(startLayerY + dy, 0, 1 - layer.height),
      });
    }
    function onUp() {
      window.removeEventListener("pointermove", onMove);
      window.removeEventListener("pointerup", onUp);
    }
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  function handleResizeStart(e: React.PointerEvent, layer: ImageLayer, corner: Corner) {
    e.stopPropagation();
    e.preventDefault();
    const container = containerRef.current;
    if (!container) return;
    const rect = container.getBoundingClientRect();
    const startX = e.clientX;
    const startY = e.clientY;
    const start = { x: layer.x, y: layer.y, width: layer.width, height: layer.height };
    setSelectedId(layer.id);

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
    }
    window.addEventListener("pointermove", onMove);
    window.addEventListener("pointerup", onUp);
  }

  function moveInStack(id: string, direction: 1 | -1) {
    setLayers((prev) => {
      const idx = prev.findIndex((l) => l.id === id);
      const newIdx = idx + direction;
      if (idx === -1 || newIdx < 0 || newIdx >= prev.length) return prev;
      const copy = [...prev];
      [copy[idx], copy[newIdx]] = [copy[newIdx], copy[idx]];
      return copy;
    });
  }

  function deleteLayer(id: string) {
    setLayers((prev) => prev.filter((l) => l.id !== id));
    setSelectedId((prev) => (prev === id ? null : prev));
  }

  function handleReset() {
    setLayers(initialLayers.map((l) => ({ ...l })));
    setSelectedId(null);
  }

  async function handleRenderAndUse() {
    setRendering(true);
    try {
      const result = await api.renderLayers(token, postId, backgroundImageLink, layers);
      onApply(result.image_link, api.imageUrl(result.image_url), layers);
    } catch (err) {
      notifications.show({
        title: "Could not render this layout",
        message: err instanceof ApiError ? err.message : "Please try again.",
        color: "red",
      });
    } finally {
      setRendering(false);
    }
  }

  const CORNERS: Corner[] = ["nw", "ne", "sw", "se"];
  const CORNER_CURSOR: Record<Corner, string> = {
    nw: "nwse-resize",
    se: "nwse-resize",
    ne: "nesw-resize",
    sw: "nesw-resize",
  };

  return (
    <Group align="stretch" gap={0} h="100%" wrap="nowrap">
      <Box
        style={{ flex: 1, display: "flex", alignItems: "center", justifyContent: "center", overflow: "auto" }}
        p="lg"
        onPointerDown={() => setSelectedId(null)}
      >
        <Box
          ref={containerRef}
          pos="relative"
          style={{
            width: "min(100%, 1000px)",
            border: "1px solid var(--mantine-color-dark-4)",
            borderRadius: 8,
            overflow: "hidden",
            containerType: "inline-size",
          }}
        >
          <img src={backgroundImageUrl} style={{ width: "100%", display: "block" }} draggable={false} />

          {layers.map((layer) => {
            const selected = layer.id === selectedId;
            const style: React.CSSProperties = {
              position: "absolute",
              left: `${layer.x * 100}%`,
              top: `${layer.y * 100}%`,
              width: `${layer.width * 100}%`,
              height: `${layer.height * 100}%`,
              outline: selected ? "2px solid var(--mantine-color-violet-5)" : "1px dashed rgba(124,58,237,0.5)",
              cursor: "move",
              touchAction: "none",
              display: "flex",
              alignItems: layer.type === "text" ? "flex-start" : "center",
              justifyContent: layer.type === "text" ? "flex-start" : "center",
              boxSizing: "border-box",
            };
            return (
              <div
                key={layer.id}
                style={style}
                onPointerDown={(e) => handleDragStart(e, layer)}
                onClick={(e) => e.stopPropagation()}
              >
                {layer.type === "text" ? (
                  <div
                    style={{
                      width: "100%",
                      height: "100%",
                      overflow: "hidden",
                      color: "#1a1a2e",
                      fontFamily:
                        "Inter, -apple-system, 'Segoe UI', Roboto, sans-serif",
                      fontWeight: 700,
                      fontSize: "clamp(10px, 3.2cqw, 40px)",
                      lineHeight: 1.25,
                      whiteSpace: "pre-wrap",
                      pointerEvents: "none",
                    }}
                  >
                    {layer.text}
                  </div>
                ) : (
                  layer.asset_link && (
                    <img
                      src={api.imageUrl(`/assets/files/${layer.asset_link}`)}
                      style={{ width: "100%", height: "100%", objectFit: "contain", pointerEvents: "none" }}
                      draggable={false}
                    />
                  )
                )}

                {selected && (
                  <>
                    <ActionIcon
                      size="sm"
                      color="red"
                      variant="filled"
                      radius="xl"
                      style={{ position: "absolute", top: -12, right: -12 }}
                      onPointerDown={(e) => e.stopPropagation()}
                      onClick={() => deleteLayer(layer.id)}
                    >
                      <IconTrash size={12} />
                    </ActionIcon>
                    {CORNERS.map((corner) => (
                      <div
                        key={corner}
                        onPointerDown={(e) => handleResizeStart(e, layer, corner)}
                        style={{
                          position: "absolute",
                          width: 12,
                          height: 12,
                          borderRadius: "50%",
                          background: "var(--mantine-color-violet-5)",
                          border: "2px solid white",
                          cursor: CORNER_CURSOR[corner],
                          top: corner.startsWith("n") ? -6 : undefined,
                          bottom: corner.startsWith("s") ? -6 : undefined,
                          left: corner.endsWith("w") ? -6 : undefined,
                          right: corner.endsWith("e") ? -6 : undefined,
                        }}
                      />
                    ))}
                  </>
                )}
              </div>
            );
          })}
        </Box>
      </Box>

      <Divider orientation="vertical" />

      <ScrollArea w={320} p="md" bg="var(--surface-subtle)">
        <Stack>
          <Alert icon={<IconInfoCircle size={16} />} color="violet" variant="light">
            Drag to move, drag a corner handle to resize, click the trash icon to delete. Reordering the
            list below changes which layer sits in front - this fixes overlap. Nothing is saved until you
            render.
          </Alert>

          <Stack gap={4}>
            <Text size="sm" fw={500}>
              Layers (front to back)
            </Text>
            {[...layers]
              .map((layer, idx) => ({ layer, idx }))
              .reverse()
              .map(({ layer, idx }) => (
                <Group
                  key={layer.id}
                  justify="space-between"
                  wrap="nowrap"
                  p={6}
                  style={{
                    borderRadius: 6,
                    background:
                      layer.id === selectedId ? "var(--mantine-color-violet-light)" : "transparent",
                    cursor: "pointer",
                  }}
                  onClick={() => setSelectedId(layer.id)}
                >
                  <Group gap={6} wrap="nowrap" style={{ overflow: "hidden" }}>
                    {layer.type === "text" ? <IconTypography size={16} /> : <IconPhoto size={16} />}
                    <Text size="sm" truncate>
                      {layerLabel(layer)}
                    </Text>
                  </Group>
                  <Group gap={2} wrap="nowrap">
                    <ActionIcon
                      size="sm"
                      variant="subtle"
                      disabled={idx === layers.length - 1}
                      onClick={(e) => {
                        e.stopPropagation();
                        moveInStack(layer.id, 1);
                      }}
                      title="Bring forward"
                    >
                      <IconArrowUp size={14} />
                    </ActionIcon>
                    <ActionIcon
                      size="sm"
                      variant="subtle"
                      disabled={idx === 0}
                      onClick={(e) => {
                        e.stopPropagation();
                        moveInStack(layer.id, -1);
                      }}
                      title="Send backward"
                    >
                      <IconArrowDown size={14} />
                    </ActionIcon>
                    <ActionIcon
                      size="sm"
                      variant="subtle"
                      color="red"
                      onClick={(e) => {
                        e.stopPropagation();
                        deleteLayer(layer.id);
                      }}
                      title="Delete"
                    >
                      <IconTrash size={14} />
                    </ActionIcon>
                  </Group>
                </Group>
              ))}
            {layers.length === 0 && (
              <Text size="sm" c="dimmed">
                No layers left - the image will show just the background.
              </Text>
            )}
          </Stack>

          <Button variant="default" leftSection={<IconRestore size={16} />} onClick={handleReset} fullWidth>
            Reset to default layout
          </Button>

          <Divider my="xs" />

          <Button
            leftSection={<IconCheck size={16} />}
            onClick={handleRenderAndUse}
            loading={rendering}
            fullWidth
          >
            Render &amp; use this image
          </Button>
          <Button variant="default" onClick={onClose} fullWidth>
            Close
          </Button>
        </Stack>
      </ScrollArea>
    </Group>
  );
}
