import { infiniteQueryOptions, queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type FindingRecord = Schemas["FindingView"];
export type FindingRecordDetail = Schemas["FindingDetail"];
export type FindingStatus = FindingRecord["status"];

export const FINDING_STATUSES = [
  "verified",
  "reopened",
  "intermittent",
  "suspected",
  "inconclusive",
  "not_reproduced",
  "resolved",
  "false_positive",
  "ignored",
] as const satisfies readonly FindingStatus[];

export type FindingFilters = {
  project_id?: string;
  status?: FindingStatus;
  severity?: FindingRecord["severity"];
  category?: string;
  q?: string;
  open_only?: boolean;
  assignee?: string;
};

const PAGE_SIZE = 100;

export const findingsQuery = (filters: FindingFilters) =>
  infiniteQueryOptions({
    queryKey: ["findings", "list", filters],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/findings", {
          params: {
            query: { ...filters, before: pageParam, limit: PAGE_SIZE },
          },
        }),
      ),
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page) =>
      page.length === PAGE_SIZE ? page.at(-1)?.last_seen : undefined,
  });

/** The lasting record of a finding that one run reported. Null until its workflow has ended. */
export const recordOfQuery = (projectId: string, fingerprint: string) =>
  queryOptions({
    queryKey: ["findings", "of", projectId, fingerprint],
    queryFn: async () =>
      (
        await unwrap(
          api.GET("/findings", {
            params: { query: { project_id: projectId, fingerprint, limit: 1 } },
          }),
        )
      )[0] ?? null,
    refetchInterval: (query) => (query.state.data === null ? 5000 : false),
  });

export const findingQuery = (id: string) =>
  queryOptions({
    queryKey: ["findings", id],
    queryFn: () =>
      unwrap(
        api.GET("/findings/{finding_id}", {
          params: { path: { finding_id: id } },
        }),
      ),
  });
