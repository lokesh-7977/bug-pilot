import {
  useSuspenseInfiniteQuery,
  useSuspenseQuery,
} from "@tanstack/react-query";
import { createFileRoute, Link } from "@tanstack/react-router";
import { Plus } from "lucide-react";
import { BugsBySeverity, BugsPerRun } from "~/features/overview/charts";
import { metricsQuery } from "~/features/overview/queries";
import { projectsQuery } from "~/features/projects/queries";
import { isLive, runsQuery } from "~/features/runs/queries";
import { QuickScanForm } from "~/features/runs/quick-scan-form";
import { RunTable } from "~/features/runs/run-table";
import { capabilitiesQuery } from "~/features/settings/queries";
import { SystemStatusPanel } from "~/features/settings/system-status";
import {
  formatDuration,
  formatNumber,
  formatPercent,
  formatUsd,
  plural,
} from "~/shared/lib/format";
import { buttonStyle } from "~/shared/ui/button";
import { Page, PageHeader, Panel, PanelHeader } from "~/shared/ui/layout";

export const Route = createFileRoute("/_app/overview")({
  loader: ({ context: { queryClient } }) =>
    Promise.all([
      queryClient.ensureQueryData(metricsQuery),
      queryClient.ensureQueryData(capabilitiesQuery),
      queryClient.ensureQueryData(projectsQuery),
      queryClient.ensureInfiniteQueryData(runsQuery()),
    ]),
  head: () => ({ meta: [{ title: "Overview | BugPilot" }] }),
  component: Overview,
});

const CHARTED_RUNS = 20;

function Overview() {
  const { data: metrics } = useSuspenseQuery(metricsQuery);
  const { data: projects } = useSuspenseQuery(projectsQuery);
  const { data } = useSuspenseInfiniteQuery(runsQuery());
  const runs = data.pages.flat();

  if (runs.length === 0) return <GettingStarted />;

  const live = runs.filter((run) => isLive(run.status));
  const ended = runs.filter((run) => !isLive(run.status));

  return (
    <Page>
      <PageHeader
        title="Overview"
        description={`${plural(projects.length, "project")}, ${plural(metrics.runs_total, "run")} so far`}
        actions={
          <Link to="/runs/new" className={buttonStyle({ tone: "solid" })}>
            <Plus aria-hidden />
            New run
          </Link>
        }
      />

      {live.length > 0 && (
        <Panel>
          <PanelHeader title="In progress" />
          <RunTable runs={live} />
        </Panel>
      )}

      <Panel>
        <dl className="grid grid-cols-2 lg:grid-cols-4">
          <Stat
            label="Verified bugs"
            value={formatNumber(metrics.verified_findings)}
          />
          <Stat
            label="Came back when repeated"
            value={
              metrics.verification_success_rate !== null &&
              formatPercent(metrics.verification_success_rate)
            }
            hint="Of the problems checked twice"
          />
          <Stat
            label="Typical run"
            value={
              metrics.p50_duration_seconds !== null &&
              formatDuration(metrics.p50_duration_seconds)
            }
            hint={
              metrics.p95_duration_seconds !== null
                ? `Slowest about ${formatDuration(metrics.p95_duration_seconds)}`
                : undefined
            }
          />
          <Stat
            label="Model cost per run"
            value={
              metrics.estimated_cost_per_model_run_usd !== null &&
              formatUsd(metrics.estimated_cost_per_model_run_usd)
            }
            hint={
              metrics.runs_using_a_model
                ? `Upper estimate, ${plural(metrics.runs_using_a_model, "run")}`
                : "No run has used a model"
            }
          />
        </dl>
      </Panel>

      {ended.length > 0 && (
        <div className="grid items-stretch gap-6 lg:grid-cols-[minmax(0,3fr)_minmax(0,2fr)]">
          <Panel>
            <PanelHeader
              title="Verified bugs in each run"
              description={
                ended.length > CHARTED_RUNS
                  ? `Last ${CHARTED_RUNS} finished runs`
                  : "Finished runs"
              }
            />
            <BugsPerRun runs={ended.slice(0, CHARTED_RUNS)} />
          </Panel>
          <Panel>
            <PanelHeader
              title="Verified bugs by severity"
              description="All measured runs"
            />
            <BugsBySeverity counts={metrics.verified_findings_by_severity} />
          </Panel>
        </div>
      )}

      {ended.length > 0 && (
        <Panel>
          <PanelHeader title="Latest results">
            <Link
              to="/runs"
              className="text-ink-2 underline underline-offset-4 hover:text-ink"
            >
              All runs
            </Link>
          </PanelHeader>
          <RunTable runs={ended.slice(0, 5)} />
        </Panel>
      )}
      <p className="text-sm text-ink-3">{metrics.scope}</p>
    </Page>
  );
}

function Stat({
  label,
  value,
  hint,
}: {
  label: string;
  value: string | false;
  hint?: string;
}) {
  return (
    <div className="grid content-start gap-1 border-line p-4 not-first:border-l max-lg:nth-3:border-l-0 max-lg:nth-[n+3]:border-t">
      <dt className="text-ink-2">{label}</dt>
      <dd className="grid gap-0.5">
        {value === false ? (
          <span className="text-2xl leading-8 text-ink-3">No data yet</span>
        ) : (
          <span className="text-2xl font-semibold leading-8 tracking-tight">
            {value}
          </span>
        )}
        {hint && <span className="text-sm text-ink-3">{hint}</span>}
      </dd>
    </div>
  );
}

function GettingStarted() {
  const { data: setup } = useSuspenseQuery(capabilitiesQuery);
  return (
    <Page className="max-w-2xl">
      <PageHeader
        title="Find the first bug"
        description="Enter the address of a web app. The first results usually take about a minute."
      />
      <Panel className="p-5">
        <QuickScanForm signIn={setup.saved_sessions} />
      </Panel>
      <SystemStatusPanel />
      <p className="text-ink-2">
        No AI model is needed for this.{" "}
        <Link
          to="/integrations"
          className="underline underline-offset-4 hover:text-ink"
        >
          Connect one later
        </Link>{" "}
        to test forms and user journeys.
      </p>
    </Page>
  );
}
