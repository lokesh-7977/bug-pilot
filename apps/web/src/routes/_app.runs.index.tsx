import { useQuery, useSuspenseInfiniteQuery } from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { Play, Plus } from "lucide-react";
import { z } from "zod";
import { projectsQuery } from "~/features/projects/queries";
import { type RunStatus, runsQuery } from "~/features/runs/queries";
import { RunTable } from "~/features/runs/run-table";
import { Button, buttonStyle } from "~/shared/ui/button";
import { Select } from "~/shared/ui/field";
import { EmptyState, Page, PageHeader, Panel } from "~/shared/ui/layout";
import { statusLook } from "~/shared/ui/status";

const STATUSES = [
  "queued",
  "running",
  "paused",
  "completed",
  "completed_read_only",
  "budget_exhausted",
  "flow_unfinished",
  "interrupted",
  "failed",
  "cancelled",
] as const satisfies RunStatus[];

export const Route = createFileRoute("/_app/runs/")({
  validateSearch: z.object({
    project: z.string().optional().catch(undefined),
    status: z.enum(STATUSES).optional().catch(undefined),
  }),
  loaderDeps: ({ search }) => ({
    project_id: search.project,
    status: search.status,
  }),
  loader: ({ context, deps }) =>
    context.queryClient.ensureInfiniteQueryData(runsQuery(deps)),
  head: () => ({ meta: [{ title: "Runs | BugPilot" }] }),
  component: Runs,
});

const statusName = (status: RunStatus) =>
  status === "completed_read_only"
    ? "Completed, page checks only"
    : statusLook(status).label;

function Runs() {
  const search = Route.useSearch();
  const navigate = Route.useNavigate();
  const { data: projects } = useQuery(projectsQuery);
  const { data, hasNextPage, fetchNextPage, isFetchingNextPage } =
    useSuspenseInfiniteQuery(
      runsQuery({ project_id: search.project, status: search.status }),
    );
  const runs = data.pages.flat();
  const filtered = Boolean(search.project || search.status);

  return (
    <Page>
      <PageHeader
        title="Runs"
        description="Every time BugPilot opened one of your projects."
        actions={
          <Link to="/runs/new" className={buttonStyle({ tone: "solid" })}>
            <Plus aria-hidden />
            New run
          </Link>
        }
      />
      <div className="flex flex-wrap gap-2">
        <Select
          aria-label="Project"
          className="w-52"
          value={search.project ?? ""}
          onChange={(event) =>
            navigate({
              search: (prev) => ({
                ...prev,
                project: event.target.value || undefined,
              }),
            })
          }
        >
          <option value="">All projects</option>
          {projects?.map((project) => (
            <option key={project.id} value={project.id}>
              {project.name}
            </option>
          ))}
        </Select>
        <Select
          aria-label="Status"
          className="w-60"
          value={search.status ?? ""}
          onChange={(event) =>
            navigate({
              search: (prev) => ({
                ...prev,
                status: (event.target.value ||
                  undefined) as typeof search.status,
              }),
            })
          }
        >
          <option value="">Any status</option>
          {STATUSES.map((status) => (
            <option key={status} value={status}>
              {statusName(status)}
            </option>
          ))}
        </Select>
        {filtered && (
          <Button tone="ghost" onClick={() => navigate({ search: {} })}>
            Clear filters
          </Button>
        )}
      </div>
      <Panel>
        {runs.length === 0 ? (
          <EmptyState
            icon={Play}
            title={filtered ? "No runs match these filters" : "No runs yet"}
          >
            {filtered
              ? "Choose another project or status."
              : "Start one to see what BugPilot finds in your app."}
          </EmptyState>
        ) : (
          <RunTable runs={runs} />
        )}
      </Panel>
      {hasNextPage && (
        <Button
          className="justify-self-center"
          pending={isFetchingNextPage}
          onClick={() => fetchNextPage()}
        >
          Show older runs
        </Button>
      )}
    </Page>
  );
}
