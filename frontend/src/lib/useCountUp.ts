import { useEffect, useRef, useState } from "react";
import { useReducedMotion } from "@mantine/hooks";

/** A whole number that counts up to `target` over `ms` instead of jumping, so a percentage that arrives in steps (a
 * save's progress, checked about every second) climbs one by one. A lower target (a save started again) shows at once,
 * and so does every change when the reader asked for reduced motion. */
export function useCountUp(target: number, ms = 700): number {
  const reduceMotion = useReducedMotion();
  const [shown, setShown] = useState(target);
  const value = useRef(target); // where the count is, between whole numbers

  useEffect(() => {
    const from = value.current;
    if (reduceMotion || target <= from) {
      value.current = target;
      setShown(target);
      return;
    }
    const start = performance.now();
    let frame = requestAnimationFrame(function step(now) {
      const t = Math.min(1, (now - start) / ms);
      value.current = from + (target - from) * t;
      setShown(Math.floor(value.current));
      if (t < 1) frame = requestAnimationFrame(step);
    });
    return () => cancelAnimationFrame(frame);
  }, [target, ms, reduceMotion]);

  return shown;
}
