import { layoutPages, NODE } from "~/features/runs/page-graph";
import { cn } from "~/shared/lib/cn";
import { formatDuration } from "~/shared/lib/format";
import {
  SegmentBar,
  SeverityMark,
  Status,
  StatusIcon,
} from "~/shared/ui/status";
import { findings, links, pages, run, total } from "./example-run";

const graph = layoutPages({ pages, navigation: links });
const percent = (value: number, of: number) => `${(100 * value) / of}%`;

function ExampleMap() {
  return (
    <div className="dotted flex items-center overflow-hidden">
      {/* On a phone the map keeps a readable size and runs off the edge. */}
      <div
        className="relative w-full min-w-[46rem] shrink-0"
        style={{ aspectRatio: `${graph.width} / ${graph.height}` }}
      >
        <svg
          viewBox={`0 0 ${graph.width} ${graph.height}`}
          className="absolute inset-0 size-full fill-none stroke-running/55"
          strokeWidth="1.5"
          aria-hidden="true"
        >
          {graph.edges.map((edge) => (
            <path key={edge.to} d={edge.path} />
          ))}
        </svg>
        <ul aria-label="Pages BugPilot found">
          {graph.nodes.map((node) => {
            const page = pages.find((item) => item.url === node.url);
            if (!page) return null;
            return (
              <li
                key={node.url}
                className="absolute text-xs"
                style={{
                  left: percent(node.x, graph.width),
                  top: percent(node.y, graph.height),
                  width: percent(NODE.width, graph.width),
                }}
              >
                <span className="mb-1 block truncate font-mono">
                  {page.path}
                </span>
                <img
                  src={page.image}
                  alt=""
                  width={504}
                  height={306}
                  className="block h-auto w-full rounded-md border border-line-strong"
                />
                <span
                  className={cn(
                    "mt-1 block",
                    page.bugs ? "text-fail-ink" : "text-ink-2",
                  )}
                >
                  {page.note}
                </span>
              </li>
            );
          })}
        </ul>
      </div>
    </div>
  );
}

/** The run page, drawn with the product's own parts and the data of one finished run. */
export function RunWindow({ className }: { className?: string }) {
  return (
    <div
      className={cn(
        "overflow-hidden rounded-xl bg-surface shadow-floating",
        className,
      )}
    >
      <div className="grid gap-2 border-b px-4 py-3.5 sm:px-5">
        <p className="font-medium">{run.goal}</p>
        <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
          <Status status="completed" className="font-medium" />
          <span className="text-ink-2">
            {run.passed} passed, {run.failed} failed, {findings.length} verified
            bugs
          </span>
          <SegmentBar
            className="min-w-32 flex-1"
            total={total}
            segments={[
              { tone: "pass", count: run.passed, label: "passed" },
              { tone: "fail", count: run.failed, label: "failed" },
            ]}
          />
          <span className="font-mono text-sm text-ink-2">
            {formatDuration(run.seconds)}
          </span>
        </div>
      </div>
      <div className="grid lg:grid-cols-[minmax(0,1fr)_19rem]">
        <ExampleMap />
        <div className="border-t p-4 lg:border-l lg:border-t-0 lg:p-5">
          <p className="font-medium">Verified bugs</p>
          <ul className="mt-3 grid gap-3.5">
            {findings.map((item) => (
              <li
                key={item.title}
                className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-2.5"
              >
                <StatusIcon status="verified" className="mt-0.5" />
                <span className="grid gap-0.5">
                  {item.title}
                  <span className="flex flex-wrap gap-x-3 text-sm text-ink-2">
                    <SeverityMark severity={item.severity} />
                    <span className="font-mono text-xs leading-5">
                      {item.path}
                    </span>
                  </span>
                </span>
              </li>
            ))}
          </ul>
        </div>
      </div>
    </div>
  );
}
