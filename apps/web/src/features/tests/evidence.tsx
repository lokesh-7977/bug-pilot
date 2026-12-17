import { useQuery } from "@tanstack/react-query";
import { Download } from "lucide-react";
import { type RefObject, useState } from "react";
import { artifactUrl } from "~/features/runs/queries";
import { cn } from "~/shared/lib/cn";
import { formatMilliseconds } from "~/shared/lib/format";
import { buttonStyle } from "~/shared/ui/button";
import { Choice } from "~/shared/ui/field";
import { Notice, Skeleton } from "~/shared/ui/layout";

type LogLine = { at_ms: number } & (
  | {
      kind: "request";
      method: string;
      url: string;
      type: string;
      status?: number;
      duration_ms?: number | null;
      error?: string;
    }
  | { kind: "console"; level: string; text: string }
);

const isBad = (line: LogLine) =>
  line.kind === "request"
    ? Boolean(line.error) || (line.status ?? 0) >= 400
    : line.level === "error" || line.level === "exception";

const clock = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

/** The recording of one test, if it was kept. */
export function Recording({
  runId,
  name,
  video,
  jumps = true,
}: {
  runId: string;
  name: string;
  video: RefObject<HTMLVideoElement | null>;
  /** Whether the steps beside it carry times. */
  jumps?: boolean;
}) {
  return (
    <figure className="grid gap-1.5">
      <video
        ref={video}
        src={artifactUrl(runId, name)}
        controls
        muted
        playsInline
        preload="metadata"
        className="max-h-[28rem] w-full rounded-md border border-line-strong bg-tint"
      />
      <figcaption className="text-sm text-ink-3">
        Recording of the browser.
        {jumps && " Choose the time of a step to jump to it."}
      </figcaption>
    </figure>
  );
}

/** Requests and console messages, in the order they happened. */
export function RequestLog({ runId, name }: { runId: string; name: string }) {
  const [onlyBad, setOnlyBad] = useState(false);
  const log = useQuery({
    queryKey: ["runs", runId, "log", name],
    queryFn: async () => {
      const answer = await fetch(artifactUrl(runId, name));
      if (!answer.ok) throw new Error("The log is no longer stored");
      return (await answer.json()) as LogLine[];
    },
    staleTime: Number.POSITIVE_INFINITY,
  });
  if (log.isPending) return <Skeleton className="h-32" />;
  if (log.error) return <Notice tone="error">{log.error.message}</Notice>;
  const bad = log.data.filter(isBad).length;
  const shown = onlyBad ? log.data.filter(isBad) : log.data;
  return (
    <div className="grid gap-2">
      <Choice
        kind="checkbox"
        label={`Only problems (${bad})`}
        checked={onlyBad}
        onChange={(event) => setOnlyBad(event.target.checked)}
      />
      {shown.length === 0 ? (
        <p className="text-ink-2">
          {onlyBad
            ? "No request failed, and the page logged no error."
            : "Nothing was recorded."}
        </p>
      ) : (
        <ol className="max-h-80 overflow-auto rounded-sm bg-tint p-2 font-mono text-sm">
          {shown.map((line, index) => (
            <li
              // biome-ignore lint/suspicious/noArrayIndexKey: the log never changes
              key={index}
              className={cn(
                "flex gap-3 px-1 py-0.5",
                isBad(line) && "text-fail-ink",
              )}
            >
              <span className="w-14 shrink-0 text-right text-ink-3">
                {clock(line.at_ms)}
              </span>
              <span className="min-w-0 [overflow-wrap:anywhere]">
                {line.kind === "request" ? (
                  <>
                    {line.method} {line.url}{" "}
                    <span className="text-ink-3">
                      {line.error ?? line.status}
                      {line.duration_ms != null &&
                        `, ${formatMilliseconds(line.duration_ms)}`}
                    </span>
                  </>
                ) : (
                  <>
                    Console {line.level}: {line.text}
                  </>
                )}
              </span>
            </li>
          ))}
        </ol>
      )}
    </div>
  );
}

export function EvidenceFiles({
  runId,
  files,
}: {
  runId: string;
  files: [label: string, name: string | undefined][];
}) {
  const kept = files.filter((item): item is [string, string] =>
    Boolean(item[1]),
  );
  if (!kept.length) return null;
  return (
    <div className="flex flex-wrap gap-2">
      {kept.map(([label, name]) => (
        <a
          key={name}
          href={artifactUrl(runId, name)}
          download={name}
          className={buttonStyle({ size: "sm" })}
        >
          <Download aria-hidden />
          {label}
        </a>
      ))}
    </div>
  );
}
