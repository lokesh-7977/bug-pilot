import { queryOptions, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Layers, Play } from "lucide-react";
import { useState } from "react";
import { ProjectRole } from "~/features/projects/project-role";
import { isLive, isMoving, type RunStatus } from "~/features/runs/queries";
import { api, type Schemas, unwrap } from "~/shared/api/client";
import { humanize, plural } from "~/shared/lib/format";
import { Button, buttonStyle } from "~/shared/ui/button";
import {
  EmptyState,
  Notice,
  Panel,
  Skeleton,
  Table,
  Td,
  Th,
} from "~/shared/ui/layout";
import { Status } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { testsQuery } from "./queries";
import { RunTestsDialog } from "./run-tests-dialog";

type Suite = Schemas["SuiteOverview"];

export const allSuitesQuery = queryOptions({
  // Below "tests", so that everything that changes tests or runs refreshes it too.
  queryKey: ["tests", "suites"],
  queryFn: () => unwrap(api.GET("/suites")),
  refetchInterval: ({ state }) =>
    state.data?.some(
      (item) => item.last_run && isMoving(item.last_run.status as RunStatus),
    )
      ? 4000
      : false,
});

export function AllSuites() {
  const suites = useQuery(allSuitesQuery);
  const [running, setRunning] = useState<Suite | null>(null);
  if (suites.isPending) return <Skeleton className="h-60" />;
  if (suites.error) return <Notice tone="error">{suites.error.message}</Notice>;
  if (!suites.data.length) {
    return (
      <Panel>
        <EmptyState
          icon={Layers}
          title="No suites yet"
          action={
            <Link to="/projects" className={buttonStyle({ tone: "solid" })}>
              Open a project
            </Link>
          }
        >
          A suite is a group of saved tests that run together, such as a short
          smoke test after every deployment. Make one in a project, under Test.
        </EmptyState>
      </Panel>
    );
  }
  return (
    <>
      <Panel>
        <Table>
          <thead>
            <tr>
              <Th>Suite</Th>
              <Th className="hidden sm:table-cell">Project</Th>
              <Th className="hidden md:table-cell">Tests</Th>
              <Th>Last run</Th>
              <Th>
                <span className="sr-only">Actions</span>
              </Th>
            </tr>
          </thead>
          <tbody>
            {suites.data.map((item) => (
              <tr key={item.id} className="hover:bg-tint/50">
                <Td>
                  <Link
                    to="/projects/$projectId"
                    params={{ projectId: item.project_id }}
                    search={{ tab: "suites" }}
                    className="font-medium underline-offset-4 hover:underline"
                  >
                    {item.name}
                  </Link>
                  <span className="block text-sm text-ink-3">
                    {humanize(item.category)}
                  </span>
                </Td>
                <Td className="hidden sm:table-cell">{item.project_name}</Td>
                <Td className="hidden md:table-cell">
                  {plural(item.case_ids.length, "test")}
                  {item.ready < item.case_ids.length && (
                    <span className="block text-sm text-ink-3">
                      {item.case_ids.length - item.ready} not approved
                    </span>
                  )}
                </Td>
                <Td>
                  <LastRun run={item.last_run} />
                </Td>
                <Td className="text-right">
                  <ProjectRole projectId={item.project_id}>
                    <Button
                      needs="run"
                      size="sm"
                      aria-label={`Run ${item.name}`}
                      disabled={!item.ready}
                      onClick={() => setRunning(item)}
                    >
                      <Play aria-hidden />
                      Run
                    </Button>
                  </ProjectRole>
                </Td>
              </tr>
            ))}
          </tbody>
        </Table>
      </Panel>
      {running && <RunSuite suite={running} onClose={() => setRunning(null)} />}
    </>
  );
}

function LastRun({ run }: { run: Suite["last_run"] }) {
  if (!run) return <span className="text-ink-3">Not run yet</span>;
  const status = run.status as RunStatus;
  const failed = run.tests?.failed ?? 0;
  return (
    <Link
      to="/runs/$runId"
      params={{ runId: run.id }}
      className="grid justify-items-start underline-offset-4 hover:underline"
    >
      <Status
        status={
          status === "completed" && failed > 0 ? "tests_failed" : run.status
        }
      />
      <span className="text-sm text-ink-3">
        {!isLive(status) &&
          run.tests &&
          `${run.tests.passed ?? 0} of ${run.tests.total ?? 0} passed, `}
        <Time value={run.created_at} relative />
      </span>
    </Link>
  );
}

function RunSuite({ suite, onClose }: { suite: Suite; onClose: () => void }) {
  // The dialog warns about tests that change data, so it needs the tests themselves.
  const { data: tests } = useQuery(testsQuery(suite.project_id));
  if (!tests) return null;
  return (
    <RunTestsDialog
      projectId={suite.project_id}
      suiteId={suite.id}
      name={suite.name}
      tests={tests.filter(
        (item) =>
          suite.case_ids.includes(item.id) && item.status === "approved",
      )}
      open
      onOpenChange={onClose}
    />
  );
}
