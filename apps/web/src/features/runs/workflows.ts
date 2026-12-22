import { keepPreviousData, queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { plural } from "~/shared/lib/format";
import type { Segment } from "~/shared/ui/status";

export type Workflow = Schemas["WorkflowView"];
export type CaseRow = Schemas["CaseRow"];

export const PAGE_ROWS = 50;

/** What the address of the page says about the value table. */
export type CaseFilters = {
  q?: string;
  category?: string;
  result?: CaseRow["status"];
  sort?: SortKey;
  down?: boolean;
  at?: number;
};
export const SORT_KEYS = [
  "position",
  "title",
  "field",
  "value",
  "category",
  "status",
  "duration_ms",
] as const;
export type SortKey = (typeof SORT_KEYS)[number];
export const CASE_STATUSES = [
  "planned",
  "passed",
  "failed",
  "observation",
  "inconclusive",
  "blocked",
  "skipped",
  "cancelled",
] as const;

/** The same names that the coverage of a workflow uses. */
export const KINDS_OF_TEST: Record<string, string> = {
  positive: "Correct use",
  missing: "Missing input",
  negative: "Wrong input",
  boundary: "Limits",
  duplicates: "Duplicates",
  relationship: "Fields that belong together",
  security: "Unusual text",
  error: "Faults",
  recovery: "Recovery",
  race: "Order of answers",
  permission: "Rights",
  exploratory: "Exploration",
};

const queryOf = (filters: CaseFilters, workflow?: string) => ({
  workflow: workflow || undefined,
  search: filters.q || undefined,
  category: filters.category || undefined,
  status: filters.result,
  sort: filters.sort,
  descending: filters.down || undefined,
});

/** One page of the value table. Asked for again while the run goes on. */
export const casesQuery = (
  runId: string,
  filters: CaseFilters,
  moving: boolean,
  workflow?: string,
) =>
  queryOptions({
    queryKey: ["runs", runId, "cases", workflow ?? "", filters],
    queryFn: () =>
      unwrap(
        api.GET("/runs/{run_id}/cases", {
          params: {
            path: { run_id: runId },
            query: {
              ...queryOf(filters, workflow),
              limit: PAGE_ROWS,
              offset: filters.at ?? 0,
            },
          },
        }),
      ),
    placeholderData: keepPreviousData,
    refetchInterval: moving ? 3000 : false,
  });

export function exportUrl(
  runId: string,
  kind: "csv" | "json",
  filters: CaseFilters,
  workflow?: string,
) {
  const query = new URLSearchParams();
  for (const [key, value] of Object.entries(queryOf(filters, workflow)))
    if (value !== undefined) query.set(key, String(value));
  return `/api/runs/${runId}/cases/export/${kind}${query.size ? `?${query}` : ""}`;
}

/** What a live run does now, did last and does next. */
export function nowOf(
  workflows: Workflow[],
  cases: Iterable<CaseRow>,
  lastCase: CaseRow | null,
) {
  const active = workflows.find((item) => item.status === "running");
  const waiting = workflows.filter((item) => item.status === "waiting");
  const planned = [...cases].find(
    (item) => item.workflow === active?.id && item.status === "planned",
  );
  return {
    active,
    position: active ? workflows.indexOf(active) + 1 : 0,
    last: lastCase?.title,
    next: planned?.title ?? waiting[0]?.name,
    waiting: waiting.length,
  };
}

const UNCLEAR = ["observation", "inconclusive", "blocked"];
const LEFT_OUT = ["skipped", "cancelled"];

/** Did some of these tests not pass? */
export const hasFailing = (workflows: Workflow[]) =>
  workflows.some((item) =>
    ["failed", ...UNCLEAR].some((key) => (item.counts[key] ?? 0) > 0),
  );

/** Counts of one workflow, or of a whole run, as parts of a bar. Left out is never passed. */
export function segmentsOf(workflows: Workflow[]): {
  segments: Segment[];
  total: number;
  done: number;
} {
  const sum = (...statuses: string[]) =>
    workflows.reduce(
      (total, item) =>
        total + statuses.reduce((n, key) => n + (item.counts[key] ?? 0), 0),
      0,
    );
  const segments: Segment[] = [
    { tone: "pass", count: sum("passed"), label: "passed" },
    { tone: "fail", count: sum("failed"), label: "failed" },
    { tone: "blocked", count: sum(...UNCLEAR), label: "unclear" },
    { tone: "idle", count: sum(...LEFT_OUT), label: "left out" },
  ];
  const done = segments.reduce((total, item) => total + item.count, 0);
  return { segments, done, total: done + sum("planned") };
}

export function summaryOf(workflow: Workflow) {
  if (workflow.status === "waiting")
    return workflow.depends_on.length
      ? `Waits for ${workflow.depends_on.join(", ")}`
      : "Waiting for its turn";
  const { segments, done, total } = segmentsOf([workflow]);
  if (workflow.status === "running") return `${done} of ${total} tests done`;
  const parts = segments
    .filter((item) => item.count > 0)
    .map((item) => `${item.count} ${item.label}`);
  if (workflow.findings.length)
    parts.push(plural(workflow.findings.length, "finding"));
  return parts.join(", ") || workflow.reason || "Nothing to test";
}
