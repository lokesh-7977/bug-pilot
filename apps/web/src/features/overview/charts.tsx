import { Link } from "@tanstack/react-router";
import type { RunSummary } from "~/features/runs/queries";
import { humanize, plural } from "~/shared/lib/format";
import { SEVERITY_ORDER, statusLook } from "~/shared/ui/status";
import { formatDateTime } from "~/shared/ui/time";
import { Tooltip } from "~/shared/ui/tooltip";

/** A round number at or above the largest value, so the axis has clean ticks. */
function niceMax(value: number) {
  for (const step of [2, 4, 6, 8, 10, 20, 40, 60, 80, 100])
    if (value <= step) return step;
  return Math.ceil(value / 100) * 100;
}

const verifiedIn = (run: RunSummary) =>
  run.findings.filter((item) => item.status === "verified").length;

/** One column per run, oldest on the left. Each column opens its run. */
export function BugsPerRun({ runs }: { runs: RunSummary[] }) {
  const ordered = [...runs].reverse();
  const counts = ordered.map(verifiedIn);
  const max = niceMax(Math.max(1, ...counts));
  const first = ordered[0];
  const last = ordered.at(-1);

  return (
    <div className="grid gap-2 p-4">
      <div className="grid grid-cols-[1.75rem_minmax(0,1fr)]">
        <div
          aria-hidden
          className="relative h-44 text-right text-xs tabular-nums text-ink-3 [&>span]:absolute [&>span]:right-2.5 [&>span]:-translate-y-1/2"
        >
          <span className="top-0">{max}</span>
          <span className="top-1/2">{max / 2}</span>
          <span className="top-full">0</span>
        </div>
        <div className="relative h-44 border-b border-line-strong">
          <span
            aria-hidden
            className="absolute inset-x-0 top-0 border-t border-line"
          />
          <span
            aria-hidden
            className="absolute inset-x-0 top-1/2 border-t border-line"
          />
          <ol className="absolute inset-0 flex justify-around">
            {ordered.map((run, index) => {
              const count = counts[index] ?? 0;
              return (
                <li
                  key={run.id}
                  className="flex h-full min-w-0 flex-1 justify-center"
                >
                  <Tooltip
                    content={
                      <>
                        <strong className="block font-medium">
                          {plural(count, "verified bug")}
                        </strong>
                        <span className="block text-ink-2">
                          {run.project_name}, {formatDateTime(run.created_at)}
                        </span>
                        <span className="block text-ink-3">
                          {statusLook(run.status).label}
                        </span>
                      </>
                    }
                  >
                    <Link
                      to="/runs/$runId"
                      params={{ runId: run.id }}
                      aria-label={`${plural(count, "verified bug")}, ${run.project_name}, ${run.objective}`}
                      className="group relative flex w-full max-w-10 items-end justify-center rounded-sm hover:bg-tint"
                    >
                      <span
                        className="w-full max-w-5 rounded-t-sm bg-accent transition-opacity group-hover:opacity-80"
                        style={{
                          height: count ? `${(100 * count) / max}%` : 2,
                        }}
                      />
                    </Link>
                  </Tooltip>
                </li>
              );
            })}
          </ol>
        </div>
      </div>
      <div
        className="flex justify-between pl-7 text-xs text-ink-3"
        suppressHydrationWarning
      >
        <span suppressHydrationWarning>
          {first && formatDateTime(first.created_at)}
        </span>
        {ordered.length > 1 && (
          <span suppressHydrationWarning>
            {last && formatDateTime(last.created_at)}
          </span>
        )}
      </div>
    </div>
  );
}

/** Every level is listed, so an empty one reads as zero and not as missing. */
export function BugsBySeverity({ counts }: { counts: Record<string, number> }) {
  const max = Math.max(1, ...Object.values(counts));
  return (
    <dl className="grid gap-3.5 p-4">
      {SEVERITY_ORDER.map((severity) => {
        const count = counts[severity] ?? 0;
        return (
          <div
            key={severity}
            className="grid grid-cols-[6.5rem_minmax(0,1fr)] items-center gap-x-3"
          >
            <dt className="text-ink-2">{humanize(severity)}</dt>
            <dd className="flex items-center gap-2.5">
              <span
                aria-hidden
                className="h-3.5 rounded-r-sm bg-accent"
                // Leaves room for the number at the end of the longest bar.
                style={{
                  width: count ? `calc(${count / max} * (100% - 3rem))` : 2,
                }}
              />
              <span className="tabular-nums">{count}</span>
            </dd>
          </div>
        );
      })}
    </dl>
  );
}
