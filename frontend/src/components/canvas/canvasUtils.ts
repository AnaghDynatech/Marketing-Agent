import { useCallback, useEffect, useRef, useState } from "react";

// Helpers for the canvas edit window (no components here, so Fast Refresh stays happy).

// ---- Image facts ----
export function aspectName(w: number, h: number): string {
  const r = w / h;
  if (Math.abs(r - 1) < 0.02) return "LinkedIn square";
  if (Math.abs(r - 0.8) < 0.02) return "LinkedIn portrait (4:5)";
  if (Math.abs(r - 1.91) < 0.05) return "LinkedIn landscape (1.91:1)";
  return r > 1 ? "Landscape" : "Portrait";
}

export function fileKind(link: string): string {
  const ext = link.split(".").pop()?.toUpperCase();
  return ext && ext.length <= 4 ? ext : "Image";
}

/** True when a key event comes from a text field, where single-key shortcuts must not fire. */
export function isTyping(e: KeyboardEvent): boolean {
  const t = e.target as HTMLElement | null;
  if (!t) return false;
  return t.isContentEditable || t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.tagName === "SELECT";
}

// ---- Zoom: fit-to-stage by default, manual steps after +/- ----
const ZOOM_STEPS = [0.1, 0.2, 0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.25, 1.5, 2, 3, 4];

export function useStageZoom(dims: { width: number; height: number } | null, reserve: { x: number; y: number }) {
  const stageRef = useRef<HTMLDivElement>(null);
  const [stage, setStage] = useState<{ w: number; h: number } | null>(null);
  const [manual, setManual] = useState<number | null>(null);

  useEffect(() => {
    const el = stageRef.current;
    if (!el) return;
    const ro = new ResizeObserver(([entry]) => {
      setStage({ w: entry.contentRect.width, h: entry.contentRect.height });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);

  const fit =
    dims && stage
      ? Math.max(0.05, Math.min(2, (stage.w - reserve.x) / dims.width, (stage.h - reserve.y) / dims.height))
      : 1;
  const zoom = manual ?? fit;

  const zoomIn = useCallback(() => {
    setManual(ZOOM_STEPS.find((s) => s > zoom + 0.001) ?? ZOOM_STEPS[ZOOM_STEPS.length - 1]);
  }, [zoom]);
  const zoomOut = useCallback(() => {
    setManual([...ZOOM_STEPS].reverse().find((s) => s < zoom - 0.001) ?? ZOOM_STEPS[0]);
  }, [zoom]);
  const fitToStage = useCallback(() => setManual(null), []);

  return { stageRef, zoom, zoomIn, zoomOut, fitToStage, isFit: manual === null };
}

/** Resolve a colour token to a value the 2D canvas API understands. */
export function tokenColor(name: string): string {
  const probe = document.createElement("span");
  probe.style.color = `var(${name})`;
  probe.style.display = "none";
  document.body.appendChild(probe);
  const value = getComputedStyle(probe).color;
  probe.remove();
  return value;
}
