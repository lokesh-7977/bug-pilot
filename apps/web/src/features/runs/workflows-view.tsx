import { Link } from "@tanstack/react-router";
import { ListChecks } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "~/shared/lib/cn";
import {
  formatDuration,
  formatUsd,
  humanize,
  pagePath,
  plural,
} from "~/shared/lib/format";
import { EmptyState, Panel, PanelHeader } from "~/shared/ui/layout";
import {
  ActivityGlyph,
  SegmentBar,
  Status,
  StatusIcon,
} from "~/shared/ui/status";
import type { RunModel } from "./model";
import { isMoving, type RunSummary } from "./queries";
import { ValueTable } from "./value-table";
import {
  type CaseFilters,
  hasFailing,
  nowOf,
  segmentsOf,
  summaryOf,
  type Workflow,
} from "./workflows";

type Search = Record<string, unknown>;

/** The queue in its order. At most one workflow is being worked on. */
export function WorkflowList({
  workflows,
  selected,
  className,
}: {
  workflows: Workflow[];
  selected?: string;
  className?: string;
}) {
  return (
    <ol className={cn("grid content-start gap-0.5", className)}>
      {workflows.map((item) => (
        <li key={item.id}>
          <Link
            to="."
            search={(previous: Search) => ({
              ...previous,
              view: "workflows" as const,
              workflow: item.id,
              at: undefined,
            })}
            aria-current={item.id === selected ? "true" : undefined}
            className={cn(
              "flex w-full items-start gap-3 rounded-md px-2 py-2 transition-colors hover:bg-tint",
              item.id === selected && "bg-tint",
            )}
          >
            <span className="mt-1 grid w-4 shrink-0 place-items-center">
              {item.status === "running" ? (
                <ActivityGlyph />
              ) : (
                <StatusIcon status={item.status} />
              )}
            </span>
            <span className="min-w-0 flex-1">
              <span className="block leading-snug [overflow-wrap:anywhere]">
                {item.name}
              </span>
              <span className="block truncate font-mono text-xs text-ink-3">
                {pagePath(item.page_url)}
              </span>
              <span className="block text-sm text-ink-3">
                {summaryOf(item)}
              </span>
            </span>
          </Link>
        </li>
      ))}
    </ol>
  );
}

export function WorkflowsView({
  run,
  model,
  selected,
  filters,
}: {
  run: RunSummary;
  model: RunModel;
  selected?: string;
  filters: CaseFilters;
}) {
  const moving = isMoving(run.status);
  const shown =
    model.workflows.find((item) => item.id === selected) ??
    model.workflows.find((item) => item.status === "running") ??
    model.workflows.find((item) => item.status === "completed_with_findings") ??
    model.workflows[0];
  if (!shown) {
    return (
      <Panel>
        <EmptyState icon={ListChecks} title="No workflows yet">
          {moving
            ? "BugPilot is looking for forms and lists. Each one becomes a workflow, and they are tested one after another."
            : "This run has no workflows. It was made by an older version, or it did not get far enough."}
        </EmptyState>
      </Panel>
    );
  }
  return (
    <div className="grid items-start gap-5 lg:grid-cols-[19rem_minmax(0,1fr)]">
      {moving && <Now model={model} />}
      <Panel className="p-2 lg:sticky lg:top-4 lg:max-h-[calc(100dvh-2rem)] lg:overflow-y-auto">
        <WorkflowList workflows={model.workflows} selected={shown.id} />
      </Panel>
      <div className="grid min-w-0 gap-5">
        <WorkflowReport workflow={shown} model={model} />
        <ValueTable
          key={shown.id}
          runId={run.id}
          moving={moving && ["running", "waiting"].includes(shown.status)}
          filters={filters}
          workflow={shown.id}
          failing={hasFailing([shown])}
        />
      </div>
    </div>
  );
}

/** Where a live run is in its queue and in the app. */
function Now({ model }: { model: RunModel }) {
  const now = nowOf(model.workflows, model.cases.values(), model.lastCase);
  if (!now.active && !now.waiting) return null;
  return (
    <Panel className="p-4 lg:col-span-2">
      <dl className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <Fact label="Working on">
          {now.active
            ? `${now.active.name} (${now.position} of ${model.workflows.length})`
            : "Choosing the next workflow"}
        </Fact>
        <Fact label="Screen">{model.place || "Not known yet"}</Fact>
        <Fact label="Done and saved">{now.last ?? "Nothing yet"}</Fact>
        <Fact label="Next">
          {now.next ?? "The report of this workflow"}
          <span className="block text-sm text-ink-3">
            {now.waiting
              ? `${plural(now.waiting, "workflow")} waiting`
              : "This is the last workflow"}
          </span>
        </Fact>
      </dl>
    </Panel>
  );
}

function Fact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="grid content-start gap-0.5">
      <dt className="text-sm text-ink-3">{label}</dt>
      <dd className="[overflow-wrap:anywhere]">{children}</dd>
    </div>
  );
}

function WorkflowReport({
  workflow,
  model,
}: {
  workflow: Workflow;
  model: RunModel;
}) {
  const { segments, total } = segmentsOf([workflow]);
  const open = ["waiting", "running"].includes(workflow.status);
  const findings = workflow.findings
    .map((id) => model.findings.find((item) => item.id === id))
    .filter((item) => item !== undefined);
  return (
    <Panel>
      <PanelHeader title={workflow.name} description={workflow.objective}>
        <Status status={workflow.status} />
      </PanelHeader>
      <div className="grid gap-5 p-4">
        <div className="grid gap-2">
          <SegmentBar
            segments={segments}
            total={total}
            active={workflow.status === "running"}
          />
          <p className="text-ink-2">{summaryOf(workflow)}</p>
          {!open && workflow.reason && (
            <p className="text-ink-2">{workflow.reason}</p>
          )}
        </div>
        {!open && (
          <dl className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <Fact label="Page">{pagePath(workflow.page_url)}</Fact>
            <Fact label="Time">
              {formatDuration(workflow.duration_ms / 1000)}
            </Fact>
            <Fact label="AI cost, upper estimate">
              {formatUsd(workflow.cost_usd)}
            </Fact>
            <Fact label="Left behind">{workflow.cleanup}</Fact>
          </dl>
        )}
        {findings.length > 0 && (
          <section>
            <h3 className="mb-1 font-medium">Findings</h3>
            <ul className="grid gap-1.5">
              {findings.map((item) => (
                <li key={item.id} className="flex flex-wrap gap-x-3">
                  <Status status={item.status} />
                  <Link
                    to="."
                    search={{ view: "findings", finding: item.id }}
                    className="underline underline-offset-4"
                  >
                    {item.title}
                  </Link>
                  {item.regression_status !== "not_generated" && (
                    <span className="text-sm text-ink-3">
                      Saved test: {humanize(item.regression_status ?? "")}
                    </span>
                  )}
                </li>
              ))}
            </ul>
          </section>
        )}
        {workflow.coverage.length > 0 && <Coverage workflow={workflow} />}
        {workflow.limits.length > 0 && (
          <section>
            <h3 className="mb-1 font-medium">What this cannot tell you</h3>
            <ul className="grid list-disc gap-1 pl-5 text-ink-2 marker:text-ink-3">
              {workflow.limits.map((item) => (
                <li key={item}>{item}</li>
              ))}
            </ul>
          </section>
        )}
      </div>
    </Panel>
  );
}

/** Every kind of test is listed. One that was left out says why. */
function Coverage({ workflow }: { workflow: Workflow }) {
  return (
    <section>
      <h3 className="mb-2 font-medium">Kinds of tests</h3>
      <ul className="grid gap-x-8 gap-y-2 md:grid-cols-2">
        {workflow.coverage.map((item) => (
          <li key={item.category} className="flex items-baseline gap-3">
            <span
              className={cn(
                "w-12 shrink-0 text-right font-mono text-sm",
                !item.planned && "text-ink-3",
              )}
            >
              {item.planned ? `${item.executed}/${item.planned}` : "0"}
            </span>
            <span className="min-w-0">
              {item.name}
              {item.reason && (
                <span className="block text-sm text-ink-3">{item.reason}</span>
              )}
            </span>
          </li>
        ))}
      </ul>
    </section>
  );
}
