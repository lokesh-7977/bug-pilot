import {
  infiniteQueryOptions,
  type QueryClient,
  queryOptions,
} from "@tanstack/react-query";
import { api, type Schemas, unwrap } from "~/shared/api/client";

export type Workspace = Schemas["WorkspaceView"];
export type Member = Schemas["MemberView"];
export type Invitation = Schemas["InvitationView"];

export const inWorkspace = (workspace_id: string) => ({
  params: { path: { workspace_id } },
});

export const workspacesQuery = queryOptions({
  queryKey: ["workspaces"],
  queryFn: () => unwrap(api.GET("/workspaces")),
});

export const membersQuery = (id: string) =>
  queryOptions({
    queryKey: ["workspaces", id, "members"],
    queryFn: () =>
      unwrap(api.GET("/workspaces/{workspace_id}/members", inWorkspace(id))),
  });

export const invitationsQuery = (id: string) =>
  queryOptions({
    queryKey: ["workspaces", id, "invitations"],
    queryFn: () =>
      unwrap(
        api.GET("/workspaces/{workspace_id}/invitations", inWorkspace(id)),
      ),
  });

/** Roles decide what is visible everywhere, so everything that depends on them is read again. */
export const refreshAccess = (client: QueryClient) =>
  Promise.all(
    ["workspaces", "projects", "runs", "findings"].map((key) =>
      client.invalidateQueries({ queryKey: [key] }),
    ),
  );

const PAGE = 100;

export const auditLogQuery = (workspace_id: string, q: string) =>
  infiniteQueryOptions({
    queryKey: ["audit-log", workspace_id, q],
    queryFn: ({ pageParam }) =>
      unwrap(
        api.GET("/audit-log", {
          params: {
            query: {
              limit: PAGE,
              workspace_id: workspace_id || undefined,
              q: q || undefined,
              before: pageParam,
            },
          },
        }),
      ),
    initialPageParam: undefined as number | undefined,
    getNextPageParam: (page) =>
      page.length === PAGE ? page.at(-1)?.id : undefined,
  });
