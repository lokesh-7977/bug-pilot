import { Download, FileText } from "lucide-react";
import type { ReactNode } from "react";
import { downloadText } from "~/shared/lib/download";
import {
  formatDuration,
  formatNumber,
  formatUsd,
  humanize,
  pagePath,
} from "~/shared/lib/format";
import { Button, buttonStyle } from "~/shared/ui/button";
import { EmptyState, Panel, PanelHeader } from "~/shared/ui/layout";
import { CHECKS } from "./checks";
import type { RunReport, RunSummary } from "./queries";
import { reportMarkdown } from "./report-markdown";
import { SpeedPanel } from "./speed-panel";

function Facts({ items }: { items: [string, ReactNode][] }) {
  return (
    <dl className="px-4 py-1.5">
      {items.map(([label, value]) => (
        <div
          key={label}
          className="flex items-baseline justify-between gap-6 border-t border-line py-2 first:border-t-0"
        >
          <dt className="text-ink-2">{label}</dt>
          <dd className="text-right [overflow-wrap:anywhere]">{value}</dd>
        </div>
      ))}
    </dl>
  );
}

const ofTotal = (part = 0, total = 0) =>
  `${formatNumber(part)} of ${formatNumber(total)}`;

export function ReportView({
  run,
  report,
}: {
  run: RunSummary;
  report?: RunReport;
}) {
  if (!report?.status) {
    return (
      <Panel>
        <EmptyState
          icon={FileText}
          title="The report is written when the run ends"
        >
          You can follow the run in the other tabs until then.
        </EmptyState>
      </Panel>
    );
  }
  const { coverage = {}, reliability = {}, audit } = report;
  const name = `bugpilot-${run.id.slice(0, 8)}`;
  const failures = Object.entries(reliability.failures_by_class ?? {});

  return (
    <div className="grid gap-6">
      <div className="flex flex-wrap gap-2">
        <Button
          onClick={() =>
            downloadText(
              `${name}.md`,
              "text/markdown",
              reportMarkdown(run, report),
            )
          }
        >
          <Download aria-hidden />
          Markdown
        </Button>
        <a
          href={`/api/runs/${run.id}/report`}
          download={`${name}.json`}
          className={buttonStyle()}
        >
          <Download aria-hidden />
          JSON
        </a>
      </div>
      <div className="grid items-start gap-6 lg:grid-cols-2">
        <Panel>
          <PanelHeader title="What was covered" />
          <Facts
            items={[
              ["Pages found", formatNumber(coverage.pages_discovered ?? 0)],
              ["Pages checked", formatNumber(coverage.pages_audited ?? 0)],
              ...(coverage.similar_pages
                ? ([
                    [
                      "Skipped, same as a checked page",
                      formatNumber(coverage.similar_pages),
                    ],
                  ] as [string, string][])
                : []),
              ...(coverage.pages_not_opened
                ? ([
                    [
                      "Found but not opened",
                      formatNumber(coverage.pages_not_opened),
                    ],
                  ] as [string, string][])
                : []),
              [
                "Hidden parts opened",
                formatNumber(coverage.interface_states_revealed ?? 0),
              ],
              ...(coverage.fields_found
                ? ([
                    [
                      "Filters and other fields used",
                      ofTotal(coverage.fields_used, coverage.fields_found),
                    ],
                  ] as [string, string][])
                : []),
              [
                "Controls left alone",
                formatNumber(coverage.controls_unexplored ?? 0),
              ],
              [
                "Forms tested",
                ofTotal(
                  coverage.forms_with_executed_scenarios,
                  coverage.forms_discovered,
                ),
              ],
              [
                "Tests run",
                ofTotal(
                  coverage.datasets_attempted,
                  coverage.datasets_generated,
                ),
              ],
            ]}
          />
        </Panel>
        <Panel>
          <PanelHeader title="What it used" />
          <Facts
            items={[
              [
                "Time",
                `${formatDuration(report.elapsed_seconds ?? 0)} of ${formatDuration(run.budget.max_seconds)}`,
              ],
              ["Browser steps", ofTotal(report.tools, run.budget.max_tools)],
              [
                "Model",
                run.submits_forms && report.provider !== "none"
                  ? (report.provider ?? "Unknown")
                  : "None",
              ],
              [
                "Model calls",
                ofTotal(report.model_calls, run.budget.max_model_calls),
              ],
              ["Tokens", formatNumber(report.tokens ?? 0)],
              [
                "Cost, upper estimate",
                formatUsd(report.estimated_cost_usd ?? 0),
              ],
            ]}
          />
        </Panel>
        {audit?.status && (
          <Panel>
            <PanelHeader
              title="Page checks"
              description={
                audit.status === "completed" ? "Finished" : "Stopped early"
              }
            />
            <Facts
              items={[
                [
                  "Checks",
                  audit.checks?.map((key) => CHECKS[key].label).join(", ") ||
                    "None",
                ],
                [
                  "Screen sizes",
                  Object.entries(audit.viewports ?? {})
                    .map(
                      ([label, [width, height]]) =>
                        `${label} ${width}×${height}`,
                    )
                    .join(", ") || "None",
                ],
                ["Links followed", formatNumber(audit.links_checked ?? 0)],
                [
                  "Pages skipped",
                  audit.pages_skipped?.length
                    ? audit.pages_skipped.map(pagePath).join(", ")
                    : "None",
                ],
                ...(audit.reason
                  ? ([["Why it stopped", audit.reason]] as [string, string][])
                  : []),
              ]}
            />
          </Panel>
        )}
        <Panel>
          <PanelHeader title="Trouble along the way" />
          <Facts
            items={[
              [
                "Browser restarts",
                formatNumber(reliability.browser_relaunches ?? 0),
              ],
              ["Recoveries", formatNumber(reliability.recovery_attempts ?? 0)],
              [
                "Repeated steps avoided",
                formatNumber(reliability.repeated_actions_prevented ?? 0),
              ],
              [
                "Failures",
                failures.length
                  ? failures
                      .map(([kind, total]) => `${humanize(kind)} ${total}`)
                      .join(", ")
                  : "None",
              ],
            ]}
          />
        </Panel>
      </div>
      {Boolean(audit?.performance?.length) && (
        <SpeedPanel pages={audit?.performance ?? []} />
      )}
      <Panel>
        <PanelHeader
          title="What this run cannot tell you"
          description="A clean report is not proof that the app has no bugs."
        />
        <ul className="grid list-disc gap-1.5 py-3 pl-9 pr-4 text-ink-2 marker:text-ink-3">
          {[coverage.scope, ...(report.limitations ?? [])]
            .filter(Boolean)
            .map((item) => (
              <li key={item}>{item}</li>
            ))}
        </ul>
      </Panel>
    </div>
  );
}
