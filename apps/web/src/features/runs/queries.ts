import {
  infiniteQueryOptions,
  type QueryClient,
  queryOptions,
} from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type RunSummary = Schemas["RunSummary"];
export type RunStatus = RunSummary["status"];
export type RunReport = Schemas["RunReport"];
export type Dataset = Schemas["Dataset"];
export type Finding = Schemas["ReviewedFinding"];
export type FormInfo = Schemas["FormInfo"];
export type Outcome = Schemas["Outcome"];
export type AuditObservation = Schemas["AuditObservation"];
export type ScenarioResult = Schemas["ScenarioResult"];

const LIVE = new Set<RunStatus>([
  "queued",
  "running",
  "pause_requested",
  "paused",
  "cancel_requested",
]);
/** Not finished yet. A paused run is still live: it can be resumed. */
export const isLive = (status: RunStatus) => LIVE.has(status);
export const isMoving = (status: RunStatus) =>
  LIVE.has(status) && status !== "paused";

/** A run of saved tests can finish normally and still bring bad news. */
export const outcomeOf = (run: RunSummary) =>
  run.kind === "tests" && run.status === "completed" && run.tests?.failed
    ? "tests_failed"
    : run.status;

export type RunFilters = { project_id?: string; status?: RunStatus };
const PAGE_SIZE = 50;

export const runsQuery = (filters: RunFilters = {}) =>
  infiniteQueryOptions({
    queryKey: ["runs", "list", filters],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/runs/summaries", {
          params: {
            query: { ...filters, before: pageParam, limit: PAGE_SIZE },
          },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) =>
      page.length === PAGE_SIZE ? page[page.length - 1]?.created_at : undefined,
    // Lists have no event stream, so they poll, and only while something is moving.
    refetchInterval: ({ state }) =>
      state.data?.pages.some((page) => page.some((run) => isMoving(run.status)))
        ? 4000
        : false,
  });

const path = (run_id: string) => ({ params: { path: { run_id } } });

export const runQuery = (id: string) =>
  queryOptions({
    queryKey: ["runs", id, "summary"],
    queryFn: () => unwrap(api.GET("/runs/{run_id}/summary", path(id))),
    // Pausing and stopping change the status without an event.
    refetchInterval: ({ state }) =>
      state.data && isMoving(state.data.status) ? 4000 : false,
  });

export const reportQuery = (id: string) =>
  queryOptions({
    queryKey: ["runs", id, "report"],
    queryFn: () => unwrap(api.GET("/runs/{run_id}/report", path(id))),
    staleTime: 60_000,
  });

export const eventsKey = (id: string) => ["runs", id, "events"] as const;

/** Refresh everything derived from runs, except the event stream, which keeps itself current. */
export const refreshRuns = (client: QueryClient) =>
  Promise.all([
    client.invalidateQueries({
      queryKey: ["runs"],
      predicate: (query) => query.queryKey[2] !== "events",
    }),
    client.invalidateQueries({ queryKey: ["metrics"] }),
    // Results change what is known about findings and saved tests.
    client.invalidateQueries({ queryKey: ["findings"] }),
    client.invalidateQueries({ queryKey: ["tests"] }),
    client.invalidateQueries({ queryKey: ["projects"] }),
  ]);

export const artifactUrl = (runId: string, name: string) =>
  `/api/runs/${runId}/artifacts/${encodeURIComponent(name)}`;
