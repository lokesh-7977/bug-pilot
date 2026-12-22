import { useSuspenseQuery } from "@tanstack/react-query";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import type { ReactNode } from "react";
import { z } from "zod";
import { RunFindingsView } from "~/features/findings/run-findings-view";
import { ProjectRole } from "~/features/projects/project-role";
import { ActivityView } from "~/features/runs/activity-view";
import { JourneyView } from "~/features/runs/journey-view";
import { LiveBrowser } from "~/features/runs/live-browser";
import { PageMap } from "~/features/runs/page-map";
import { isMoving, reportQuery, runQuery } from "~/features/runs/queries";
import { ReportView } from "~/features/runs/report-view";
import { RunHeader, RunProgress } from "~/features/runs/run-header";
import { SidePanel } from "~/features/runs/side-panel";
import { signInOf } from "~/features/runs/sign-in";
import { SignInPanel, useHands } from "~/features/runs/sign-in-panel";
import { EXPECTED, TestDataView } from "~/features/runs/test-data-view";
import { useRunModel } from "~/features/runs/use-run-model";
import { ValueTable } from "~/features/runs/value-table";
import {
  CASE_STATUSES,
  hasFailing,
  SORT_KEYS,
  segmentsOf,
} from "~/features/runs/workflows";
import { WorkflowsView } from "~/features/runs/workflows-view";
import { TestRunView } from "~/features/tests/test-run-view";
import { ApiError } from "~/shared/api/client";
import { cn } from "~/shared/lib/cn";
import { Panel } from "~/shared/ui/layout";
import { TabBar, TabCount, tabStyle } from "~/shared/ui/tabs";
import { formatDateTime } from "~/shared/ui/time";

const VIEWS = [
  "live",
  "workflows",
  "map",
  "findings",
  "data",
  "activity",
  "report",
] as const;
const text = z.string().optional().catch(undefined);

export const Route = createFileRoute("/_app/runs/$runId")({
  validateSearch: z.object({
    view: z.enum(VIEWS).optional().catch(undefined),
    page: text,
    test: text,
    finding: text,
    workflow: text,
    q: text,
    sort: z.enum(SORT_KEYS).optional().catch(undefined),
    down: z.boolean().optional().catch(undefined),
    at: z.number().int().positive().optional().catch(undefined),
    category: text,
    expected: z.enum(EXPECTED).optional().catch(undefined),
    result: text,
  }),
  loader: async ({ context: { queryClient }, params }) => {
    try {
      const run = await queryClient.ensureQueryData(runQuery(params.runId));
      if (!isMoving(run.status))
        await queryClient.ensureQueryData(reportQuery(run.id));
      return {
        title: `${formatDateTime(run.created_at)}, ${run.project_name}`,
      };
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) throw notFound();
      throw error;
    }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `Run ${loaderData?.title ?? ""} | BugPilot` }],
  }),
  component: RunPage,
});

function RunPage() {
  const { runId } = Route.useParams();
  const { data: run } = useSuspenseQuery(runQuery(runId));
  // Another run must not inherit this one's stream or open panels.
  return (
    <ProjectRole projectId={run.project_id}>
      {run.kind === "tests" ? (
        <TestRunView key={runId} run={run} />
      ) : run.kind === "journey" ? (
        <JourneyView key={runId} run={run} />
      ) : (
        <RunWorkspace key={runId} runId={runId} />
      )}
    </ProjectRole>
  );
}

function RunWorkspace({ runId }: { runId: string }) {
  const search = Route.useSearch();
  const { data: run } = useSuspenseQuery(runQuery(runId));
  const { model, report, events, connection } = useRunModel(run);
  const moving = isMoving(run.status);
  const signIn = signInOf(events);
  const asking = moving && signIn && !signIn.result ? signIn : undefined;
  const { act, lost } = useHands(runId);
  const home = moving ? "live" : "map";
  const view =
    search.view && (search.view !== "live" || moving) ? search.view : home;
  const bugs = model.findings.filter(
    (item) => item.status === "verified",
  ).length;

  // Runs of older versions have no workflows, only the data that was made up for their forms.
  const tests = model.workflows.length
    ? segmentsOf(model.workflows).total
    : model.datasets.length;
  const filters = {
    q: search.q,
    category: search.category,
    result: CASE_STATUSES.find((item) => item === search.result),
    sort: search.sort,
    down: search.down,
    at: search.at,
  };

  const tabs: {
    key: (typeof VIEWS)[number];
    label: string;
    count?: ReactNode;
  }[] = [
    ...(moving ? [{ key: "live" as const, label: "Live" }] : []),
    {
      key: "workflows",
      label: "Workflows",
      count: model.workflows.length || undefined,
    },
    { key: "map", label: "Map" },
    {
      key: "findings",
      label: "Findings",
      count: model.findings.length || undefined,
    },
    {
      key: "data",
      label: "Test data",
      count: tests || undefined,
    },
    { key: "activity", label: "Activity" },
    { key: "report", label: "Report" },
  ];

  return (
    <div
      className={cn(
        "grid content-start gap-5 p-4 sm:p-6",
        // The map and the browser fill whatever height is left. Other views scroll with the page.
        (view === "map" || view === "live") &&
          "lg:h-dvh lg:min-h-[44rem] lg:grid-rows-[auto_auto_auto_minmax(0,1fr)]",
      )}
    >
      <RunHeader run={run} />
      <RunProgress
        run={run}
        model={model}
        events={events}
        connection={connection}
      />
      <TabBar label="Run">
        {tabs.map((tab) => (
          <Link
            key={tab.key}
            to="."
            search={{ view: tab.key === home ? undefined : tab.key }}
            aria-current={view === tab.key ? "page" : undefined}
            className={tabStyle(view === tab.key)}
          >
            {tab.label}
            {tab.count !== undefined && <TabCount>{tab.count}</TabCount>}
            {tab.key === "findings" && bugs > 0 && (
              <span className="sr-only">, {bugs} verified</span>
            )}
          </Link>
        ))}
      </TabBar>

      {(view === "map" || view === "live") && (
        <div className="grid min-h-0 gap-4 lg:grid-cols-[minmax(0,1fr)_21rem]">
          <Panel className="relative h-[28rem] overflow-hidden lg:h-auto">
            {view === "live" ? (
              <LiveBrowser
                runId={runId}
                queued={run.status === "queued"}
                act={asking && act}
                className="h-full"
              />
            ) : (
              <PageMap
                runId={runId}
                model={model}
                selected={search.page}
                moving={moving}
                countTests={run.submits_forms}
              />
            )}
          </Panel>
          {asking && view === "live" ? (
            <Panel className="order-first min-h-0 overflow-y-auto lg:order-none">
              <SignInPanel runId={runId} state={asking} lost={lost} />
            </Panel>
          ) : (
            <Panel className="min-h-0 lg:overflow-hidden">
              <SidePanel
                run={run}
                model={model}
                page={search.page}
                test={search.test}
              />
            </Panel>
          )}
        </div>
      )}
      {view === "findings" && (
        <RunFindingsView run={run} model={model} selected={search.finding} />
      )}
      {view === "workflows" && (
        <WorkflowsView
          run={run}
          model={model}
          selected={search.workflow}
          filters={filters}
        />
      )}
      {view === "data" &&
        (model.workflows.length ? (
          <ValueTable
            runId={runId}
            moving={moving}
            filters={filters}
            failing={hasFailing(model.workflows)}
          />
        ) : (
          <TestDataView model={model} filters={search} />
        ))}
      {view === "activity" && <ActivityView events={events} model={model} />}
      {view === "report" && <ReportView run={run} report={report} />}
    </div>
  );
}
