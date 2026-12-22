// Follows one Assistant reply as it is written (a simplified port of Docupilot's frontend/src/fd/lib/runStore.ts).
// The page shows `live` after the chat's saved messages; when the run ends, `onEnd` lets the page read the chat
// again, then `clear()` drops the live view. Leaving the chat stops following (the reply carries on in the
// background and is saved).
import { useCallback, useEffect, useRef, useState } from "react";
import { applyEvent, followRun, newLiveRun, RunGone, type AgentEvent, type LiveRun } from "./agentStream";

export function useAssistantRun({
  token,
  onEvent,
  onEnd,
}: {
  token: string | null;
  /** Every event, after the live view took it in (titles, notebook changes). */
  onEvent?: (event: AgentEvent) => void;
  /** The run ended (or its live stream is gone: `problem` says why when it is worth saying). */
  onEnd: (run: LiveRun, problem?: string) => void;
}) {
  const [live, setLive] = useState<LiveRun | null>(null);
  const controller = useRef<AbortController | null>(null);
  const handlers = useRef({ onEvent, onEnd });
  useEffect(() => {
    handlers.current = { onEvent, onEnd };
  });

  const stopFollowing = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
  }, []);

  const follow = useCallback(
    (runId: number) => {
      if (!token) return;
      stopFollowing();
      const ctrl = new AbortController();
      controller.current = ctrl;
      let run = newLiveRun(runId);
      setLive(run);
      // Text arrives a few characters at a time: show it once per frame, not once per event.
      let frame = 0;
      const show = () => {
        frame = 0;
        if (!ctrl.signal.aborted) setLive(run);
      };
      const finish = (problem?: string) => {
        if (frame) cancelAnimationFrame(frame);
        if (ctrl.signal.aborted) return;
        setLive(run);
        if (controller.current === ctrl) controller.current = null;
        handlers.current.onEnd(run, problem);
      };
      followRun(
        runId,
        token,
        (event) => {
          run = applyEvent(run, event);
          if (!frame) frame = requestAnimationFrame(show);
          handlers.current.onEvent?.(event);
        },
        { signal: ctrl.signal },
      )
        .then(() => finish())
        .catch((e: unknown) => {
          if (e instanceof RunGone) finish();
          else finish(e instanceof Error ? e.message : "The live reply was cut off.");
        });
    },
    [token, stopFollowing],
  );

  const clear = useCallback(() => setLive(null), []);

  useEffect(() => stopFollowing, [stopFollowing]);

  return { live, follow, stopFollowing, clear };
}
