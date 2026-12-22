import { useQuery } from "@tanstack/react-query";
import { Link, useSearch } from "@tanstack/react-router";
import { ChevronLeft, Download } from "lucide-react";
import { useMemo } from "react";
import { explainError } from "~/features/runs/explain-error";
import { LiveBrowser } from "~/features/runs/live-browser";
import {
  isMoving,
  outcomeOf,
  type RunStatus,
  type RunSummary,
  reportQuery,
} from "~/features/runs/queries";
import { RunHeader } from "~/features/runs/run-header";
import { NEEDS_WORK, TestPromptButton } from "~/features/runs/test-prompt";
import { useRunEvents } from "~/features/runs/use-run-model";
import type { Schemas } from "~/shared/api/client";
import type { RunEvent } from "~/shared/api/stream";
import { cn } from "~/shared/lib/cn";
import { formatDuration, formatMilliseconds } from "~/shared/lib/format";
import { buttonStyle } from "~/shared/ui/button";
import { Notice, Page, Panel, Skeleton } from "~/shared/ui/layout";
import {
  ActivityGlyph,
  SegmentBar,
  Status,
  StatusIcon,
  statusLook,
} from "~/shared/ui/status";
import { ExecutionDetail } from "./execution-detail";
import { type Execution, KINDS, runResultsQuery } from "./queries";
import { RunQuestions } from "./run-questions";

type Fixture = Schemas["FixtureResult"];
type Planned = { case_id: string; title: string; kind: keyof typeof KINDS };

/** What the run set out to do, and which tests are being done right now. */
function progressOf(events: RunEvent[]) {
  let planned: Planned[] = [];
  let environment = "";
  const active = new Set<string>();
  const fixtures: Fixture[] = [];
  for (const { kind, payload } of events) {
    const id = String(payload.case_id ?? "");
    if (kind === "tests_planned") {
      planned = payload.tests as Planned[];
      environment = String(payload.environment ?? "");
    }
    if (kind === "fixture_result") fixtures.push(payload as Fixture);
    if (kind === "test_started") active.add(id);
    if (kind === "test_result") active.delete(id);
  }
  return { planned, environment, active, fixtures };
}

const ENDED: Partial<Record<RunStatus, string>> = {
  cancelled: "Someone stopped it. Results so far are kept.",
  interrupted:
    "The worker stopped in the middle of this run. Start it again to get the missing results.",
  budget_exhausted:
    "It reached its time or step limit. The remaining tests were skipped.",
};
const ORDER = ["failed", "blocked", "inconclusive", "passed", "skipped"];

export function TestRunView({ run }: { run: RunSummary }) {
  const moving = isMoving(run.status);
  const { events, connection } = useRunEvents(run.id);
  const results = useQuery(runResultsQuery(run.id, moving));
  const { test: chosen } = useSearch({ from: "/_app/runs/$runId" });
  const {
    planned,
    environment,
    active,
    fixtures: live,
  } = useMemo(() => progressOf(events), [events]);

  const { data: report } = useQuery({
    ...reportQuery(run.id),
    enabled: !moving,
  });
  const fixtures = report?.fixtures ?? live;

  const done = new Map(results.data?.map((item) => [item.case_id, item]));
  const rows: (Planned & { result?: Execution })[] = [
    ...(results.data ?? [])
      .map((item) => ({
        case_id: item.case_id,
        title: item.title,
        kind: item.kind as Planned["kind"],
        result: item,
      }))
      .sort(
        (a, b) =>
          ORDER.indexOf(a.result.status) - ORDER.indexOf(b.result.status),
      ),
    ...planned.filter((item) => !done.has(item.case_id)),
  ];
  const selected =
    rows.find((item) => item.case_id === chosen) ??
    rows.find((item) => item.result);
  const count = (status: Execution["status"]) =>
    (results.data ?? []).filter((item) => item.status === status).length;
  const segments = [
    { tone: "pass" as const, count: count("passed"), label: "passed" },
    { tone: "fail" as const, count: count("failed"), label: "failed" },
    { tone: "blocked" as const, count: count("blocked"), label: "blocked" },
    {
      tone: "blocked" as const,
      count: count("inconclusive"),
      label: "inconclusive",
    },
    { tone: "idle" as const, count: count("skipped"), label: "skipped" },
  ];
  const total = Math.max(run.tests?.total ?? 0, rows.length);
  const explanation = run.error ? explainError(run.error) : ENDED[run.status];
  const place = run.environment || environment;

  return (
    <Page className="max-w-none gap-5">
      <RunHeader run={run} />
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2.5 rounded-lg bg-surface px-4 py-3 shadow-raised">
        <div className="flex items-center gap-2.5" role="status">
          {moving && run.status !== "queued" ? (
            <ActivityGlyph />
          ) : (
            <StatusIcon status={outcomeOf(run)} />
          )}
          <span className="font-medium">
            {statusLook(outcomeOf(run)).label}
          </span>
          <span className="text-ink-2">
            {segments
              .filter((item) => item.count)
              .map((item) => `${item.count} ${item.label}`)
              .join(", ") || (moving ? "No results yet" : "No results")}
            {place && `, in ${place}`}
          </span>
        </div>
        <SegmentBar
          segments={segments}
          total={total}
          active={moving}
          className="order-last min-w-40 basis-full sm:order-none sm:flex-1 sm:basis-40"
        />
        {run.elapsed_seconds !== null && (
          <span className="font-mono text-sm text-ink-3">
            {formatDuration(run.elapsed_seconds)}
          </span>
        )}
        {!moving && rows.length > 0 && (
          <span className="flex flex-wrap gap-2">
            {results.data?.some((item) => NEEDS_WORK.includes(item.status)) && (
              <TestPromptButton runId={run.id} />
            )}
            {(
              [
                ["junit", "xml"],
                ["markdown", "md"],
                ["json", "json"],
              ] as const
            ).map(([kind, extension]) => (
              <a
                key={kind}
                href={`/api/runs/${run.id}/export/${kind}`}
                download={`bugpilot-${run.id.slice(0, 8)}.${extension}`}
                className={buttonStyle({ size: "sm" })}
              >
                <Download aria-hidden />
                {kind === "junit"
                  ? "JUnit"
                  : kind === "json"
                    ? "JSON"
                    : "Markdown"}
              </a>
            ))}
          </span>
        )}
      </div>
      {connection === "retrying" && moving && (
        <Notice tone="warning" role="status">
          Live updates are interrupted. Reconnecting; the run itself continues.
        </Notice>
      )}
      {explanation && !moving && (
        <Notice tone={run.status === "failed" ? "error" : "warning"}>
          {explanation}
        </Notice>
      )}
      <RunQuestions runId={run.id} moving={moving} />
      {results.error && <Notice tone="error">{results.error.message}</Notice>}
      <Fixtures
        items={fixtures.filter((item) => !item.for_case)}
        className="rounded-lg bg-surface px-4 py-3 shadow-raised"
      />
      {moving && planned.some((item) => item.kind !== "api") && (
        <Panel>
          <LiveBrowser
            runId={run.id}
            queued={run.status === "queued"}
            className="h-[32rem]"
          />
        </Panel>
      )}
      {results.isPending ? (
        <Skeleton className="h-60" />
      ) : (
        rows.length > 0 && (
          <div className="grid items-start gap-6 lg:grid-cols-[22rem_minmax(0,1fr)]">
            <Panel
              aria-label="Tests"
              className={cn(
                "p-2 lg:sticky lg:top-6 lg:block lg:max-h-[calc(100dvh-3rem)] lg:overflow-y-auto",
                chosen && "hidden",
              )}
            >
              <ul>
                {rows.map((item) => (
                  <li key={item.case_id}>
                    <Link
                      to="/runs/$runId"
                      params={{ runId: run.id }}
                      search={{ test: item.case_id }}
                      aria-current={
                        item.case_id === selected?.case_id || undefined
                      }
                      className="flex gap-2.5 rounded-md px-2 py-2 transition-colors hover:bg-tint lg:aria-[current=true]:bg-tint"
                    >
                      <span className="mt-0.5 grid w-4 shrink-0 justify-items-center">
                        {active.has(item.case_id) && moving ? (
                          <ActivityGlyph className="mt-1" />
                        ) : (
                          <StatusIcon
                            status={item.result?.status ?? "queued"}
                          />
                        )}
                      </span>
                      <span className="grid min-w-0 gap-0.5">
                        <span className="leading-snug">{item.title}</span>
                        <span className="text-sm text-ink-3">
                          {item.result
                            ? `${statusLook(item.result.status).label}${item.result.flaky ? ", unstable" : ""}`
                            : active.has(item.case_id) && moving
                              ? "Running"
                              : moving
                                ? "Waiting"
                                : "Not run"}
                        </span>
                      </span>
                    </Link>
                  </li>
                ))}
              </ul>
            </Panel>
            <Panel
              className={cn(
                "grid gap-5 p-5 sm:p-6",
                !chosen && "hidden lg:grid",
              )}
            >
              <Link
                to="/runs/$runId"
                params={{ runId: run.id }}
                className="inline-flex items-center gap-1 text-ink-2 lg:hidden"
              >
                <ChevronLeft className="size-4" aria-hidden />
                All tests
              </Link>
              {selected?.result ? (
                <>
                  <header className="grid gap-2">
                    <h2 className="display text-[1.625rem] leading-tight">
                      <Link
                        to="/tests/$testId"
                        params={{ testId: selected.case_id }}
                        className="underline-offset-4 hover:underline"
                      >
                        {selected.title}
                      </Link>
                    </h2>
                    <p className="flex flex-wrap gap-x-5 gap-y-1 text-ink-2">
                      <Status
                        status={selected.result.status}
                        className="font-medium text-ink"
                      />
                      <span>{KINDS[selected.kind]}</span>
                      <span>Version {selected.result.case_version}</span>
                      <span>
                        {formatMilliseconds(selected.result.duration_ms)}
                      </span>
                    </p>
                  </header>
                  <ExecutionDetail
                    key={selected.result.id}
                    result={selected.result}
                  />
                  <Fixtures
                    items={fixtures.filter(
                      (item) => item.for_case === selected.case_id,
                    )}
                  />
                </>
              ) : (
                <p className="text-ink-2">
                  {moving ? "No result yet." : "This test was not run."}
                </p>
              )}
            </Panel>
          </div>
        )
      )}
    </Page>
  );
}

/** Setup and cleanup. A failed cleanup can leave test data behind, so it is always shown. */
function Fixtures({
  items,
  className,
}: {
  items: Fixture[];
  className?: string;
}) {
  if (!items.length) return null;
  const wrong = items.some((item) => item.status !== "passed");
  return (
    <details open={wrong} className={className}>
      <summary className="cursor-pointer text-ink-2">
        Setup and cleanup ({items.length})
      </summary>
      <ul className="mt-2 grid gap-1.5">
        {items.map((item, index) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: a test can run both before and after
          <li key={index} className="flex gap-2.5">
            <StatusIcon status={item.status} className="mt-0.5" />
            <span className="min-w-0 [overflow-wrap:anywhere]">
              {item.stage === "setup" ? "Before: " : "After: "}
              {item.title}
              {item.reason && (
                <span className="block text-ink-2">{item.reason}</span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </details>
  );
}
