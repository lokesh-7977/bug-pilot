import { Link } from "@tanstack/react-router";
import { ChevronLeft, SearchCheck } from "lucide-react";
import type { RunModel } from "~/features/runs/model";
import {
  type Finding,
  isMoving,
  type RunSummary,
} from "~/features/runs/queries";
import { cn } from "~/shared/lib/cn";
import { pagePath } from "~/shared/lib/format";
import { EmptyState, Panel } from "~/shared/ui/layout";
import {
  SEVERITY_ORDER,
  type Severity,
  SeverityMark,
  StatusIcon,
} from "~/shared/ui/status";
import { FindingDetail } from "./finding-detail";

const bySeverity = (a: Finding, b: Finding) =>
  SEVERITY_ORDER.indexOf(a.severity as Severity) -
  SEVERITY_ORDER.indexOf(b.severity as Severity);

/** Proven bugs never share a list with guesses. */
const GROUPS: { title: string; statuses: Finding["status"][] }[] = [
  { title: "Verified bugs", statuses: ["verified"] },
  { title: "Happens sometimes", statuses: ["intermittent"] },
  { title: "Needs a person", statuses: ["needs_review"] },
  { title: "Not verified", statuses: ["unverified"] },
];

export function RunFindingsView({
  run,
  model,
  selected,
}: {
  run: RunSummary;
  model: RunModel;
  selected?: string;
}) {
  const groups = GROUPS.map((group) => ({
    ...group,
    items: model.findings
      .filter((item) => group.statuses.includes(item.status))
      .sort(bySeverity),
  })).filter((group) => group.items.length > 0);
  const chosen = model.findings.find((item) => item.id === selected);
  const shown = chosen ?? groups[0]?.items[0];

  if (!shown) {
    return (
      <Panel>
        <EmptyState
          icon={SearchCheck}
          title={
            isMoving(run.status) ? "Nothing found so far" : "No bugs found"
          }
        >
          {isMoving(run.status)
            ? "Findings appear here as soon as they are seen."
            : "That covers only what this run opened and tested. See the report for what it left out."}
        </EmptyState>
      </Panel>
    );
  }

  return (
    <div className="grid items-start gap-6 lg:grid-cols-[21rem_minmax(0,1fr)]">
      <Panel
        className={cn(
          "lg:sticky lg:top-6 lg:block lg:max-h-[calc(100dvh-3rem)] lg:overflow-y-auto",
          chosen && "hidden",
        )}
        aria-label="Findings"
      >
        {groups.map((group) => (
          <div key={group.title} className="p-2">
            <h2 className="flex justify-between px-2 py-1.5 text-sm text-ink-3">
              {group.title}
              <span className="font-mono text-xs">{group.items.length}</span>
            </h2>
            <ul>
              {group.items.map((finding) => (
                <li key={finding.id}>
                  <Link
                    to="."
                    search={{ view: "findings", finding: finding.id }}
                    aria-current={finding.id === shown.id || undefined}
                    className="flex gap-2.5 rounded-md px-2 py-2 transition-colors hover:bg-tint lg:aria-[current=true]:bg-tint"
                  >
                    <StatusIcon status={finding.status} className="mt-0.5" />
                    <span className="grid min-w-0 gap-0.5">
                      <span className="leading-snug">{finding.title}</span>
                      <span className="flex min-w-0 gap-3 text-sm text-ink-3">
                        <SeverityMark severity={finding.severity} />
                        <span className="truncate font-mono text-xs leading-5">
                          {pagePath(finding.page_url)}
                        </span>
                      </span>
                    </span>
                  </Link>
                </li>
              ))}
            </ul>
          </div>
        ))}
      </Panel>
      <Panel className={cn("p-5 sm:p-6 lg:block", !chosen && "hidden")}>
        <Link
          to="."
          search={{ view: "findings" }}
          className="mb-4 inline-flex items-center gap-1 text-ink-2 lg:hidden"
        >
          <ChevronLeft className="size-4" aria-hidden />
          All findings
        </Link>
        <FindingDetail
          runId={run.id}
          projectId={run.project_id}
          finding={shown}
          form={model.forms.find(
            (item) => item.index === shown.dataset?.form_index,
          )}
        />
      </Panel>
    </div>
  );
}
