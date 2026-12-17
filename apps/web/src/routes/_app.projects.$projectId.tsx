import { useInfiniteQuery, useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { ExternalLink, Play } from "lucide-react";
import { z } from "zod";
import { NotificationsPanel } from "~/features/automation/notifications-panel";
import { SchedulesPanel } from "~/features/automation/schedules-panel";
import { Evaluations } from "~/features/evaluations";
import { FindingList } from "~/features/findings/finding-list";
import { NavigationPanel } from "~/features/navigation/navigation-panel";
import { ProductPanel } from "~/features/product/product-panel";
import { ProjectSettingsPanel } from "~/features/projects/project-settings-panel";
import { projectQuery } from "~/features/projects/queries";
import { SavedLoginsPanel } from "~/features/projects/saved-logins-panel";
import { runsQuery } from "~/features/runs/queries";
import { RunTable } from "~/features/runs/run-table";
import { ContractsPanel } from "~/features/tests/contracts-panel";
import { EnvironmentsPanel } from "~/features/tests/environments-panel";
import { SuitesPanel } from "~/features/tests/suites-panel";
import { TestsPanel } from "~/features/tests/tests-panel";
import { MapPanel } from "~/features/understanding/map-panel";
import { ProjectOverview } from "~/features/understanding/project-overview";
import { RequirementsPanel } from "~/features/understanding/requirements-panel";
import { SourcePanel } from "~/features/understanding/source-panel";
import { ApiError } from "~/shared/api/client";
import { Allowed, ROLES, RoleProvider } from "~/shared/ui/access";
import { Button, buttonStyle } from "~/shared/ui/button";
import {
  EmptyState,
  Page,
  PageHeader,
  Panel,
  Skeleton,
} from "~/shared/ui/layout";
import { SubTabBar, subTabStyle, TabBar, tabStyle } from "~/shared/ui/tabs";

const TABS = {
  overview: "Overview",
  product: "Product knowledge",
  evaluations: "Evaluations",
  map: "App map",
  screens: "Screens",
  requirements: "Requirements",
  source: "Source code",
  apis: "API specifications",
  tests: "Tests",
  suites: "Suites",
  runs: "Runs",
  findings: "Findings",
  environments: "Environments",
  logins: "Saved logins",
  schedules: "Schedules",
  notifications: "Notifications",
  settings: "Settings",
};
type Tab = keyof typeof TABS;

/** Two levels, because one row of sixteen tabs is hard to read. */
const GROUPS: { label: string; tabs: [Tab, ...Tab[]] }[] = [
  { label: "Overview", tabs: ["overview"] },
  {
    label: "Understand",
    tabs: ["product", "map", "screens", "requirements", "source", "apis"],
  },
  { label: "Test", tabs: ["tests", "suites", "runs", "evaluations"] },
  { label: "Findings", tabs: ["findings"] },
  {
    label: "Set up",
    tabs: ["environments", "logins", "schedules", "notifications", "settings"],
  },
];

export const Route = createFileRoute("/_app/projects/$projectId")({
  validateSearch: z.object({
    tab: z
      .enum(Object.keys(TABS) as [Tab, ...Tab[]])
      .optional()
      .catch(undefined),
  }),
  loader: async ({ context, params }) => {
    try {
      return await context.queryClient.ensureQueryData(
        projectQuery(params.projectId),
      );
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) throw notFound();
      throw error;
    }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.name ?? "Project"} | BugPilot` }],
  }),
  component: ProjectPage,
});

function ProjectPage() {
  const { projectId } = Route.useParams();
  const { tab = "overview" } = Route.useSearch();
  const group = GROUPS.find((item) => item.tabs.includes(tab));
  const { data: project } = useSuspenseQuery(projectQuery(projectId));

  return (
    <RoleProvider value={project.role ?? "owner"}>
      <Page>
        <PageHeader
          title={project.name}
          description={
            <span className="flex flex-wrap gap-x-4 gap-y-1">
              <a
                href={project.url}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 font-mono text-sm underline-offset-4 hover:underline"
              >
                {project.url}
                <ExternalLink className="size-3.5" aria-hidden />
                <span className="sr-only">(opens in a new tab)</span>
              </a>
              {project.workspace_name && (
                <span>
                  Shared in {project.workspace_name}. You are{" "}
                  {ROLES[project.role ?? "owner"].name}
                </span>
              )}
            </span>
          }
          actions={
            <Allowed needs="run">
              <Link
                to="/runs/new"
                search={{ project: project.id }}
                className={buttonStyle({ tone: "solid" })}
              >
                <Play aria-hidden />
                New run
              </Link>
            </Allowed>
          }
        />
        <div className="grid gap-3">
          <TabBar label="Project">
            {GROUPS.map((item) => (
              <Link
                key={item.label}
                to="."
                search={{
                  tab: item.tabs[0] === "overview" ? undefined : item.tabs[0],
                }}
                aria-current={item === group ? "page" : undefined}
                className={tabStyle(item === group)}
              >
                {item.label}
              </Link>
            ))}
          </TabBar>
          {group && group.tabs.length > 1 && (
            <SubTabBar label={group.label}>
              {group.tabs
                .filter(
                  (key) =>
                    key !== "evaluations" ||
                    ["qa", "administrator", "owner"].includes(
                      project.role ?? "owner",
                    ),
                )
                .map((key) => (
                  <Link
                    key={key}
                    to="."
                    search={{ tab: key }}
                    aria-current={tab === key ? "page" : undefined}
                    className={subTabStyle(tab === key)}
                  >
                    {TABS[key]}
                  </Link>
                ))}
            </SubTabBar>
          )}
        </div>
        {tab === "overview" && <ProjectOverview projectId={project.id} />}
        {tab === "product" && <ProductPanel projectId={project.id} />}
        {tab === "evaluations" && (
          <Allowed needs="approve">
            <Evaluations projectId={project.id} />
          </Allowed>
        )}
        {tab === "map" && <MapPanel projectId={project.id} />}
        {tab === "screens" && <NavigationPanel projectId={project.id} />}
        {tab === "requirements" && <RequirementsPanel projectId={project.id} />}
        {tab === "source" && <SourcePanel projectId={project.id} />}
        {tab === "runs" && <ProjectRuns projectId={project.id} />}
        {tab === "findings" && (
          <FindingList filters={{ project_id: project.id }} />
        )}
        {tab === "tests" && <TestsPanel projectId={project.id} />}
        {tab === "suites" && <SuitesPanel projectId={project.id} />}
        {tab === "apis" && <ContractsPanel projectId={project.id} />}
        {tab === "environments" && <EnvironmentsPanel projectId={project.id} />}
        {tab === "schedules" && <SchedulesPanel projectId={project.id} />}
        {tab === "notifications" && (
          <NotificationsPanel projectId={project.id} />
        )}
        {tab === "logins" && <SavedLoginsPanel project={project} />}
        {tab === "settings" && (
          <ProjectSettingsPanel key={project.name} project={project} />
        )}
      </Page>
    </RoleProvider>
  );
}

function ProjectRuns({ projectId }: { projectId: string }) {
  const runs = useInfiniteQuery(runsQuery({ project_id: projectId }));
  if (runs.isPending) return <Skeleton className="h-60" />;
  if (runs.error) throw runs.error;
  const items = runs.data.pages.flat();
  return (
    <>
      <Panel>
        {items.length ? (
          <RunTable runs={items} showProject={false} />
        ) : (
          <EmptyState icon={Play} title="No runs yet">
            Start one to see what BugPilot finds here.
          </EmptyState>
        )}
      </Panel>
      {runs.hasNextPage && (
        <Button
          className="justify-self-center"
          pending={runs.isFetchingNextPage}
          onClick={() => runs.fetchNextPage()}
        >
          Show older runs
        </Button>
      )}
    </>
  );
}
