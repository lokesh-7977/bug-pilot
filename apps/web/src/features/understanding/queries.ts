import { type QueryClient, queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type MapItem = Schemas["Item"];
export type ApplicationMap = Schemas["ApplicationMap"];
export type Share = Schemas["Share"];
export type Requirement = Schemas["RequirementView"];

const path = (project_id: string) => ({ params: { path: { project_id } } });

export const mapQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "map"],
    queryFn: () => unwrap(api.GET("/projects/{project_id}/map", path(id))),
  });

export const requirementsQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "requirements"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/requirements", path(id))),
  });

export const sourceQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "source"],
    queryFn: () => unwrap(api.GET("/projects/{project_id}/source", path(id))),
  });

/** The map is computed from runs, tests, requirements and code, so any of them can change it. */
export const refreshProject = (client: QueryClient, id: string) =>
  client.invalidateQueries({ queryKey: ["projects", id] });

/** Sends values as a form with files. The generated types describe files as plain text. */
export const asForm = (values: Record<string, string | File>) => {
  const form = new FormData();
  for (const [name, value] of Object.entries(values)) form.set(name, value);
  return { body: {} as never, bodySerializer: () => form };
};

export const STATES: Record<
  MapItem["state"],
  { status: string; label: string }
> = {
  untested: { status: "not_run", label: "No test" },
  not_run: { status: "queued", label: "Not run yet" },
  passing: { status: "passed", label: "Passing" },
  failing: { status: "failed", label: "Failing" },
  unclear: { status: "inconclusive", label: "No clear result" },
};

export const PLACES = {
  observed: "Seen",
  specification: "Specification",
  code: "Code",
} as const;
