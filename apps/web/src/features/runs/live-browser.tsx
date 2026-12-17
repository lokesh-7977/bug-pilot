import { Maximize, Minimize } from "lucide-react";
import { type RefObject, useEffect, useRef, useState } from "react";
import { type LivePicture, readLivePictures } from "~/shared/api/stream";
import { cn } from "~/shared/lib/cn";
import { Button } from "~/shared/ui/button";
import { ActivityGlyph } from "~/shared/ui/status";
import { doingNow, Pointer, usePointer } from "./live-pointer";
import { type Hand, handOfKey, pointIn } from "./sign-in";

const NOTHING: LivePicture = { image: null, hands: [] };

/** The newest picture of the run's browser, while someone is looking at it. */
function useLivePicture(runId: string) {
  const [picture, setPicture] = useState(NOTHING);
  useEffect(() => {
    let connection: AbortController | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    const connect = () => {
      connection = new AbortController();
      const { signal } = connection;
      readLivePictures(runId, signal, setPicture)
        // The server ends this when the run ends. Then the page shows something else.
        .catch(() => undefined)
        .finally(() => {
          if (!signal.aborted) retry = setTimeout(connect, 2000);
        });
    };
    const stop = () => {
      clearTimeout(retry);
      connection?.abort();
    };
    // Nobody sees a hidden tab, and browsers allow only a few open connections.
    const follow = () => {
      stop();
      if (!document.hidden) connect();
    };
    follow();
    document.addEventListener("visibilitychange", follow);
    return () => {
      stop();
      document.removeEventListener("visibilitychange", follow);
    };
  }, [runId]);
  return picture;
}

function useFullScreen(element: RefObject<HTMLElement | null>) {
  const [full, setFull] = useState(false);
  useEffect(() => {
    const follow = () =>
      setFull(
        element.current !== null &&
          document.fullscreenElement === element.current,
      );
    document.addEventListener("fullscreenchange", follow);
    return () => document.removeEventListener("fullscreenchange", follow);
  }, [element]);
  return full;
}

/** What BugPilot's browser shows right now. Pictures are not kept. */
export function LiveBrowser({
  runId,
  queued,
  act,
  className,
}: {
  runId: string;
  queued: boolean;
  /** Set while a person may use this browser. */
  act?: (hand: Hand) => void;
  className?: string;
}) {
  const { image, hands } = useLivePicture(runId);
  const move = usePointer(hands);
  const picture = useRef<HTMLImageElement>(null);
  const frame = useRef<HTMLElement>(null);
  const full = useFullScreen(frame);
  // Width by height. Pages are also tested at the size of a phone.
  const [shape, setShape] = useState(16 / 9);
  return (
    <figure
      ref={frame}
      className={cn(
        "grid min-h-0 grid-rows-[auto_minmax(0,1fr)] bg-surface",
        className,
      )}
    >
      <figcaption className="flex min-h-12 items-center gap-2.5 border-b border-line px-4 py-2">
        <ActivityGlyph />
        <span className="shrink-0 font-medium">Live browser</span>
        <span className="min-w-0 truncate text-ink-2">
          {act
            ? "You can click and type here"
            : image && move
              ? doingNow(move)
              : null}
        </span>
        {(full || (image && document.fullscreenEnabled)) && (
          <Button
            size="sm"
            className="ml-auto shrink-0"
            onClick={() =>
              full
                ? document.exitFullscreen()
                : frame.current?.requestFullscreen()
            }
          >
            {full ? <Minimize aria-hidden /> : <Maximize aria-hidden />}
            {full ? "Exit full screen" : "Full screen"}
          </Button>
        )}
      </figcaption>
      <div className="dotted relative grid min-h-0 place-items-center overflow-hidden p-4 [container-type:size]">
        {image ? (
          <div
            // As large as fits, so that nothing is cut off.
            style={{
              aspectRatio: shape,
              width: `min(100cqw, ${shape} * 100cqh)`,
            }}
            className="relative overflow-hidden rounded-md bg-surface ring-1 ring-line-strong"
          >
            <img
              ref={picture}
              src={`data:image/jpeg;base64,${image}`}
              alt="What the browser of this run shows now"
              onLoad={({ currentTarget: { naturalWidth, naturalHeight } }) =>
                setShape(naturalWidth / naturalHeight)
              }
              className="size-full"
            />
            {move && <Pointer move={move} />}
          </div>
        ) : (
          <p className="rounded-md bg-surface px-3 py-2 text-ink-2">
            {queued
              ? "Waiting for a free worker."
              : "No browser is open right now."}
          </p>
        )}
        {act && image && <Glass picture={picture} act={act} />}
      </div>
    </figure>
  );
}

/** An invisible text field over the picture, so that keyboards of phones work too. */
function Glass({
  picture,
  act,
}: {
  picture: RefObject<HTMLImageElement | null>;
  act: (hand: Hand) => void;
}) {
  const glass = useRef<HTMLTextAreaElement>(null);
  const at = (event: { clientX: number; clientY: number }) =>
    picture.current
      ? pointIn(
          picture.current.getBoundingClientRect(),
          event.clientX,
          event.clientY,
        )
      : undefined;

  useEffect(() => {
    const area = glass.current;
    // React listens passively, which would scroll this page as well.
    const scroll = (event: WheelEvent) => {
      const point = at(event);
      if (!point) return;
      event.preventDefault();
      act({ type: "scroll", ...point, by: event.deltaY });
    };
    area?.addEventListener("wheel", scroll, { passive: false });
    return () => area?.removeEventListener("wheel", scroll);
  });

  return (
    <textarea
      ref={glass}
      aria-label="The browser of this run. What you type here goes to it. Press Escape to leave."
      value=""
      autoComplete="off"
      autoCapitalize="off"
      autoCorrect="off"
      spellCheck={false}
      className="absolute inset-0 size-full cursor-pointer resize-none bg-transparent text-transparent caret-transparent"
      onClick={(event) => {
        const point = at(event);
        if (point) act({ type: "click", ...point });
      }}
      onChange={(event) => {
        const text = event.target.value.slice(0, 500);
        if (text) act({ type: "text", text });
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.currentTarget.blur();
          return;
        }
        const hand = handOfKey(event);
        if (!hand) return;
        event.preventDefault();
        act(hand);
      }}
    />
  );
}
