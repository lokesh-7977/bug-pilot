import { Link } from "@tanstack/react-router";
import { FileText } from "lucide-react";
import { useMemo } from "react";
import { cn } from "~/shared/lib/cn";
import { pagePath, plural } from "~/shared/lib/format";
import { ActivityGlyph } from "~/shared/ui/status";
import { MapCanvas } from "./map-canvas";
import { pageKey, type RunModel } from "./model";
import { layoutPages, NODE } from "./page-graph";
import { artifactUrl } from "./queries";

export function PageMap({
  runId,
  model,
  selected,
  moving,
  countTests,
}: {
  runId: string;
  model: RunModel;
  selected?: string;
  moving: boolean;
  /** Prepared tests only count when this run is allowed to submit forms. */
  countTests: boolean;
}) {
  const graph = useMemo(() => layoutPages(model.map), [model.map]);

  const currentPage = model.current
    ? model.datasets.find((item) => item.id === model.current?.datasetId)
        ?.page_url
    : undefined;

  if (graph.nodes.length === 0) {
    return (
      <div className="dotted grid h-full min-h-80 place-items-center p-6 text-center text-ink-2">
        {moving ? (
          <span className="inline-flex items-center gap-3">
            <ActivityGlyph />
            Pages appear here as soon as BugPilot has looked around
          </span>
        ) : (
          "This run ended before any page was recorded."
        )}
      </div>
    );
  }

  return (
    <MapCanvas graph={graph} label="Map of the pages in this run">
      <ul>
        {graph.nodes.map((node) => {
          const tests = countTests
            ? model.datasets.filter((item) => item.page_url === node.url)
            : [];
          const ran = tests.filter((item) => model.results.has(item.id)).length;
          const bugs = model.findings.filter(
            (item) => item.page_url === node.url && item.status === "verified",
          ).length;
          const shot = model.shots.get(pageKey(node.url));
          const active = selected === node.url;
          return (
            <li
              key={node.url}
              className="absolute"
              style={{ left: node.x, top: node.y, width: NODE.width }}
            >
              <Link
                to="."
                search={(previous: Record<string, unknown>) => ({
                  ...previous,
                  test: undefined,
                  page: active ? undefined : node.url,
                })}
                aria-current={active || undefined}
                className="group block rounded-md"
              >
                <span className="mb-1.5 flex items-center gap-1.5 font-mono text-sm">
                  <span className="truncate" title={node.url}>
                    {pagePath(node.url)}
                  </span>
                  {currentPage === node.url && <ActivityGlyph />}
                </span>
                <span
                  className={cn(
                    "grid h-[102px] place-items-center overflow-hidden rounded-md border bg-surface transition-shadow group-hover:shadow-floating",
                    active
                      ? "border-ink shadow-[0_0_0_1px_var(--ink)]"
                      : "border-line-strong",
                  )}
                >
                  {shot ? (
                    <img
                      src={artifactUrl(runId, shot)}
                      alt=""
                      loading="lazy"
                      className="size-full object-cover object-top"
                    />
                  ) : (
                    <FileText
                      className="size-5 text-ink-3"
                      strokeWidth={1.5}
                      aria-hidden
                    />
                  )}
                </span>
                <span className="mt-1.5 flex gap-2 whitespace-nowrap text-sm text-ink-2">
                  {tests.length > 0 && (
                    <span>
                      {ran} of {plural(tests.length, "test")}
                    </span>
                  )}
                  {bugs > 0 ? (
                    <span className="font-medium text-fail-ink">
                      {plural(bugs, "bug")}
                    </span>
                  ) : (
                    tests.length === 0 && (
                      <span>
                        {model.auditedPages.has(pageKey(node.url))
                          ? "Checked"
                          : "Opened"}
                      </span>
                    )
                  )}
                </span>
              </Link>
            </li>
          );
        })}
      </ul>
    </MapCanvas>
  );
}
