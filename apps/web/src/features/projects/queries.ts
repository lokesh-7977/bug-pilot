import { queryOptions } from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type Project = Schemas["ProjectView"];

export const projectsQuery = queryOptions({
  queryKey: ["projects"],
  queryFn: () => unwrap(api.GET("/projects")),
});

const path = (project_id: string) => ({ params: { path: { project_id } } });

export const projectQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id],
    queryFn: () => unwrap(api.GET("/projects/{project_id}", path(id))),
  });

export const knowledgeQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "knowledge"],
    queryFn: () =>
      unwrap(api.GET("/projects/{project_id}/knowledge", path(id))),
  });

export const savedLoginsQuery = (id: string) =>
  queryOptions({
    queryKey: ["projects", id, "sessions"],
    queryFn: () => unwrap(api.GET("/projects/{project_id}/sessions", path(id))),
  });
