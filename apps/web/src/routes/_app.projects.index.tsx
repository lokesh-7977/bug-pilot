import { useInfiniteQuery, useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, useNavigate } from "@tanstack/react-router";
import { Folder, Plus } from "lucide-react";
import { useState } from "react";
import { ProjectDialog } from "~/features/projects/project-dialog";
import { projectsQuery } from "~/features/projects/queries";
import { outcomeOf, runsQuery } from "~/features/runs/queries";
import { hostOf } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import {
  EmptyState,
  Page,
  PageHeader,
  Panel,
  Table,
  Td,
  Th,
} from "~/shared/ui/layout";
import { Status } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";

export const Route = createFileRoute("/_app/projects/")({
  loader: ({ context }) => context.queryClient.ensureQueryData(projectsQuery),
  head: () => ({ meta: [{ title: "Projects | BugPilot" }] }),
  component: Projects,
});

function Projects() {
  const { data: projects } = useSuspenseQuery(projectsQuery);
  const { data: runs } = useInfiniteQuery(runsQuery());
  const [adding, setAdding] = useState(false);
  const navigate = useNavigate();
  const latest = (projectId: string) =>
    runs?.pages.flat().find((run) => run.project_id === projectId);

  const shared = projects.some((project) => project.workspace_name);
  const add = (
    <Button tone="solid" onClick={() => setAdding(true)}>
      <Plus aria-hidden />
      Add project
    </Button>
  );

  return (
    <Page>
      <PageHeader
        title="Projects"
        description="The web apps BugPilot may open and test."
        actions={projects.length > 0 && add}
      />
      <Panel>
        {projects.length === 0 ? (
          <EmptyState icon={Folder} title="No projects yet" action={add}>
            Add the address of a web app you are allowed to test.
          </EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Name</Th>
                <Th>Address</Th>
                {shared && <Th>Workspace</Th>}
                <Th>Latest run</Th>
              </tr>
            </thead>
            <tbody>
              {projects.map((project) => {
                const run = latest(project.id);
                return (
                  <tr key={project.id} className="hover:bg-tint/50">
                    <Td>
                      <Link
                        to="/projects/$projectId"
                        params={{ projectId: project.id }}
                        className="font-medium underline-offset-4 hover:underline"
                      >
                        {project.name}
                      </Link>
                    </Td>
                    <Td className="font-mono text-sm text-ink-2">
                      {hostOf(project.url)}
                    </Td>
                    {shared && (
                      <Td className="text-ink-2">
                        {project.workspace_name ?? "Only you"}
                      </Td>
                    )}
                    <Td>
                      {run ? (
                        <Link
                          to="/runs/$runId"
                          params={{ runId: run.id }}
                          className="flex flex-wrap items-center gap-x-3 underline-offset-4 hover:underline"
                        >
                          <Status status={outcomeOf(run)} />
                          <span className="text-ink-3">
                            <Time value={run.created_at} relative />
                          </span>
                        </Link>
                      ) : (
                        <span className="text-ink-3">None yet</span>
                      )}
                    </Td>
                  </tr>
                );
              })}
            </tbody>
          </Table>
        )}
      </Panel>
      <ProjectDialog
        open={adding}
        onOpenChange={setAdding}
        onCreated={(project) =>
          navigate({
            to: "/projects/$projectId",
            params: { projectId: project.id },
          })
        }
      />
    </Page>
  );
}
