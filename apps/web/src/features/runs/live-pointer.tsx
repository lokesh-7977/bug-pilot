import { useEffect, useRef, useState } from "react";
import type { PointerMove } from "~/shared/api/stream";
import { cn } from "~/shared/lib/cn";

const STEP_MS = 260;

/**
 * Movements that were not shown yet, oldest first. A plain move with something after it is dropped:
 * the pointer glides to the next place anyway, and would fall behind the picture.
 */
export function waitingMoves(
  waiting: PointerMove[],
  hands: PointerMove[],
  seen: number,
) {
  const all = [...waiting, ...hands.filter((item) => item.number > seen)];
  return all.filter((item, i) => item.kind !== "move" || i === all.length - 1);
}

/** Plays the movements one by one, because several can arrive with one picture. */
export function usePointer(hands: PointerMove[]) {
  const [current, setCurrent] = useState<PointerMove | null>(null);
  const waiting = useRef<PointerMove[]>([]);
  const seen = useRef(0);
  const shown = useRef(0);
  useEffect(() => {
    const newest = hands.at(-1)?.number ?? 0;
    if (newest < seen.current) {
      // Another browser was opened, which counts from the start.
      seen.current = 0;
      waiting.current = [];
    }
    waiting.current = waitingMoves(waiting.current, hands, seen.current);
    seen.current = newest;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const play = () => {
      const pause = shown.current + STEP_MS - Date.now();
      if (!waiting.current.length) return;
      if (pause <= 0) {
        shown.current = Date.now();
        setCurrent(waiting.current.shift() ?? null);
      }
      timer = setTimeout(play, pause > 0 ? pause : STEP_MS);
    };
    play();
    return () => clearTimeout(timer);
  }, [hands]);
  return current;
}

export function doingNow(move: PointerMove) {
  const what = move.label ? ` “${move.label}”` : "";
  if (move.kind === "click") return `Clicked${what || " on the page"}`;
  if (move.kind === "type") return `Filled in${what || " a field"}`;
  return what ? `Pointing at${what}` : "";
}

/** Where BugPilot points, drawn over the picture. The tested page knows nothing of it. */
export function Pointer({ move }: { move: PointerMove }) {
  const place = { left: `${move.x * 100}%`, top: `${move.y * 100}%` };
  return (
    <span aria-hidden className="pointer-events-none absolute inset-0">
      {move.kind !== "move" && (
        <span
          key={move.number}
          style={place}
          className={cn(
            "absolute size-12 -translate-x-1/2 -translate-y-1/2 animate-[press_700ms_ease-out_both] rounded-full border-[3px]",
            move.kind === "click"
              ? "border-fail bg-fail/25"
              : "border-running bg-running/25",
          )}
        />
      )}
      <svg
        aria-hidden
        viewBox="0 0 24 24"
        style={place}
        className="absolute size-7 -translate-x-[3px] -translate-y-[2px] drop-shadow-md transition-[left,top] duration-200 ease-out"
      >
        <path
          d="M3 2l7 19 2.8-7.6L20.5 11z"
          className="fill-ink stroke-surface"
          strokeWidth="1.6"
          strokeLinejoin="round"
        />
      </svg>
    </span>
  );
}
