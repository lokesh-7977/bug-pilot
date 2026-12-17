import { Maximize, Minus, Plus } from "lucide-react";
import {
  type ReactNode,
  useCallback,
  useEffect,
  useRef,
  useState,
} from "react";
import { Button } from "~/shared/ui/button";
import type { layoutPages } from "./page-graph";

const SCALES = { min: 0.5, max: 1.5, step: 0.15 };
/** Below this, labels are too small to read. A larger map scrolls instead. */
const READABLE = 0.8;
const clamp = (value: number) =>
  Math.min(SCALES.max, Math.max(SCALES.min, value));

/** A drawing of cards and lines that can be scrolled and zoomed. `children` is the list of cards. */
export function MapCanvas({
  graph,
  label,
  dashed,
  children,
}: {
  graph: ReturnType<typeof layoutPages>;
  label: string;
  /** Lines that nobody followed yet. */
  dashed?: (from: string, to: string) => boolean;
  children: ReactNode;
}) {
  const viewport = useRef<HTMLElement>(null);
  const [scale, setScale] = useState(1);
  const fit = useCallback(() => {
    const box = viewport.current;
    if (!box) return;
    const exact = Math.min(
      box.clientWidth / graph.width,
      box.clientHeight / graph.height,
    );
    // Never enlarge to fit: a single page would become huge.
    setScale(Math.max(READABLE, Math.min(1, exact)));
  }, [graph.width, graph.height]);
  useEffect(fit, [fit]);

  return (
    <div className="relative h-full min-h-96">
      <section
        ref={viewport}
        className="dotted absolute inset-0 flex overflow-auto"
        // Scrollable regions need to be reachable without a mouse.
        // biome-ignore lint/a11y/noNoninteractiveTabindex: see above
        tabIndex={0}
        aria-label={label}
      >
        <div
          // Auto margins center a small map and, unlike justify-center, never cut off a large one.
          className="relative m-auto shrink-0"
          style={{ width: graph.width * scale, height: graph.height * scale }}
        >
          <div
            className="absolute left-0 top-0 origin-top-left"
            style={{
              width: graph.width,
              height: graph.height,
              transform: `scale(${scale})`,
            }}
          >
            <svg
              className="absolute inset-0 size-full fill-none stroke-running/55"
              strokeWidth="1.5"
              aria-hidden="true"
            >
              {graph.edges.map((edge) => (
                <path
                  key={edge.to}
                  d={edge.path}
                  strokeDasharray={
                    dashed?.(edge.from, edge.to) ? "4 5" : undefined
                  }
                />
              ))}
            </svg>
            {children}
          </div>
        </div>
      </section>
      <div className="absolute left-4 top-4 grid rounded-md bg-surface shadow-raised">
        <Button
          tone="ghost"
          size="icon"
          aria-label="Zoom out"
          disabled={scale <= SCALES.min}
          onClick={() => setScale(clamp(scale - SCALES.step))}
        >
          <Minus aria-hidden />
        </Button>
        <Button
          tone="ghost"
          size="icon"
          aria-label="Zoom in"
          disabled={scale >= SCALES.max}
          onClick={() => setScale(clamp(scale + SCALES.step))}
        >
          <Plus aria-hidden />
        </Button>
        <Button
          tone="ghost"
          size="icon"
          aria-label="Fit the map to the screen"
          onClick={fit}
        >
          <Maximize aria-hidden />
        </Button>
      </div>
    </div>
  );
}
