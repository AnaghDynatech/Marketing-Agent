// Words that come in chunks, shown as if typed. The editor's reply reaches the page in bursts (a paragraph in one or two
// pieces), so each new piece is typed out over about half a second instead of appearing at once: the chat's draft box
// and the Post tab both use it, and stay in step. With reduced motion the words show at once.
import { useEffect, useState } from "react";

// About this many frames (at 60 a second) to type each new piece.
const FRAMES_PER_PIECE = 30;

interface Typed {
  /** The text `shown` counts into. */
  base: string;
  /** How much of it is shown. */
  shown: number;
  /** Characters a frame, for the piece being typed. */
  speed: number;
}

const reducedMotion = () =>
  typeof window !== "undefined" && Boolean(window.matchMedia?.("(prefers-reduced-motion: reduce)").matches);

/** How much of `target` is shown now: what was shown, if `target` goes on from it, else all of it. */
function shownOf(t: Typed, target: string): number {
  return target.startsWith(t.base.slice(0, t.shown)) ? Math.min(t.shown, target.length) : target.length;
}

function advance(t: Typed, target: string): Typed {
  const from = shownOf(t, target);
  const speed = t.base === target ? t.speed : Math.max(1, Math.ceil((target.length - from) / FRAMES_PER_PIECE));
  return { base: target, shown: Math.min(target.length, from + speed), speed };
}

/** `target` as typed so far. Text already there when this starts shows at once; text replaced by other text too. */
export function useTyped(target: string): string {
  const [typed, setTyped] = useState<Typed>(() => ({ base: target, shown: target.length, speed: 1 }));
  const shown = reducedMotion() ? target.length : shownOf(typed, target);
  // Behind the words that came, or still counting into text since replaced (the next edit then types from its start).
  const moving = shown < target.length || typed.base !== target;
  useEffect(() => {
    if (!moving) return;
    const frame = window.requestAnimationFrame(() => setTyped((t) => advance(t, target)));
    return () => window.cancelAnimationFrame(frame);
  }, [moving, shown, target]);
  return target.slice(0, shown);
}
