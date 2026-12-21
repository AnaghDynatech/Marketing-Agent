// The canvas window gets a version's layers through localStorage, not its address: a one-pager's 40-odd layers make
// an address longer than servers accept (the dev server's limit is 16 KB, nginx's 8 KB; 21 Dec 2026). One entry per
// post version, replaced each time its canvas window opens, so a reload of the window still finds them.
import type { ImageLayer } from "../api";

export function canvasLayersKey(postId: number, versionNumber: number): string {
  return `canvas-layers:${postId}:${versionNumber}`;
}

/** Stores the layers and returns the key for the window's address; null when storage is unavailable. */
export function storeCanvasLayers(postId: number, versionNumber: number, layers: ImageLayer[]): string | null {
  const key = canvasLayersKey(postId, versionNumber);
  try {
    localStorage.setItem(key, JSON.stringify(layers));
    return key;
  } catch {
    return null;
  }
}

/** The layers the window was opened with: from localStorage (`layersKey`), else from the address (`layers`). */
export function readCanvasLayers(params: URLSearchParams): ImageLayer[] {
  const key = params.get("layersKey");
  let raw: string | null = null;
  if (key) {
    try {
      raw = localStorage.getItem(key);
    } catch {
      raw = null;
    }
  }
  raw = raw ?? params.get("layers");
  if (!raw) return [];
  try {
    const parsed: unknown = JSON.parse(raw);
    return Array.isArray(parsed) ? (parsed as ImageLayer[]) : [];
  } catch {
    return [];
  }
}
