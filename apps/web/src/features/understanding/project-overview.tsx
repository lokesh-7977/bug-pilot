import { useInfiniteQuery, useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Play } from "lucide-react";
import type { ReactNode } from "react";
import { schedulesQuery } from "~/features/automation/queries";
import { findingsQuery } from "~/features/findings/queries";
import { runsQuery } from "~/features/runs/queries";
import { RunTable } from "~/features/runs/run-table";
import { testsQuery } from "~/features/tests/queries";
import { plural } from "~/shared/lib/format";
import { Allowed } from "~/shared/ui/access";
import { buttonStyle } from "~/shared/ui/button";
import {
  EmptyState,
  Notice,
  Panel,
  PanelHeader,
  Skeleton,
} from "~/shared/ui/layout";
import { SeverityMark, Status } from "~/shared/ui/status";
import { CoverageRows } from "./coverage";
import { mapQuery } from "./queries";

export function ProjectOverview({ projectId }: { projectId: string }) {
  const map = useQuery(mapQuery(projectId));
  const runs = useInfiniteQuery(runsQuery({ project_id: projectId }));
  const findings = useInfiniteQuery(
    findingsQuery({ project_id: projectId, open_only: true }),
  );
  const tests = useQuery(testsQuery(projectId));
  const schedules = useQuery(schedulesQuery(projectId));
  const error = map.error ?? runs.error ?? findings.error ?? tests.error;
  if (error) return <Notice tone="error">{error.message}</Notice>;
  if (!map.data || !runs.data || !findings.data || !tests.data)
    return <Skeleton className="h-96" />;

  const latest = runs.data.pages.flat().slice(0, 5);
  const open = findings.data.pages.flat();
  if (latest.length === 0 && tests.data.length === 0)
    return (
      <Panel>
        <EmptyState
          icon={Play}
          title="Start with a page check"
          action={
            <Allowed needs="run">
              <Link
                to="/runs/new"
                search={{ project: projectId }}
                className={buttonStyle({ tone: "solid" })}
              >
                New run
              </Link>
            </Allowed>
          }
        >
          BugPilot opens the pages, looks for defects and learns what the app
          consists of. It needs no AI.
        </EmptyState>
      </Panel>
    );

  const go = (
    tab: "tests" | "map" | "schedules" | "requirements",
    text: string,
  ) => (
    <Link
      to="/projects/$projectId"
      params={{ projectId }}
      search={{ tab }}
      className="font-medium underline underline-offset-4"
    >
      {text}
    </Link>
  );
  const drafts = tests.data.filter((item) => item.status === "draft").length;
  const approved = tests.data.some((item) => item.status === "approved");
  const gaps = map.data.pages.total - map.data.pages.tested;
  const steps: [boolean, string, ReactNode][] = [
    [
      drafts > 0,
      `${plural(drafts, "test")} waiting for approval.`,
      go("tests", "Read them"),
    ],
    [
      gaps > 0,
      `${plural(gaps, "page")} without a test.`,
      go("map", "Close the gaps"),
    ],
    [
      map.data.requirements.total === 0,
      "BugPilot does not know what this app has to do.",
      go("requirements", "Add requirements"),
    ],
    [
      approved && schedules.data?.length === 0,
      "Tests only run when you start them.",
      go("schedules", "Add a schedule"),
    ],
  ];
  const shown = steps.filter(([applies]) => applies);

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[minmax(0,1fr)_22rem]">
      <div className="grid min-w-0 gap-6">
        <Panel>
          <PanelHeader title="Coverage">{go("map", "App map")}</PanelHeader>
          <CoverageRows map={map.data} />
        </Panel>
        {latest.length > 0 && (
          <Panel>
            <PanelHeader title="Latest runs" />
            <RunTable runs={latest} showProject={false} />
          </Panel>
        )}
      </div>
      <div className="grid min-w-0 gap-6">
        {shown.length > 0 && (
          <Panel>
            <PanelHeader title="Next steps" />
            <ul className="grid gap-3 p-4">
              {shown.map(([, text, link]) => (
                <li key={text}>
                  {text} {link}
                </li>
              ))}
            </ul>
          </Panel>
        )}
        <Panel>
          <PanelHeader title="Open findings" />
          {open.length === 0 ? (
            <p className="p-4 text-ink-2">None.</p>
          ) : (
            <ul>
              {open.slice(0, 5).map((item) => (
                <li
                  key={item.id}
                  className="grid gap-1 border-t border-line px-4 py-3 first:border-t-0"
                >
                  <Link
                    to="/findings/$findingId"
                    params={{ findingId: item.id }}
                    className="underline-offset-4 hover:underline"
                  >
                    {item.title}
                  </Link>
                  <span className="flex flex-wrap gap-3 text-sm text-ink-2">
                    <Status status={item.status} />
                    <SeverityMark severity={item.severity} />
                  </span>
                </li>
              ))}
            </ul>
          )}
        </Panel>
      </div>
    </div>
  );
}
