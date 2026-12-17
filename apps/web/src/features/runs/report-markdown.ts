import {
  formatDuration,
  formatUsd,
  pagePath,
  plural,
} from "~/shared/lib/format";
import type { Finding, RunReport, RunSummary } from "./queries";

const line = (text: string) => text.replaceAll(/\s+/g, " ").trim();

function section(finding: Finding) {
  return [
    `### ${line(finding.title)}`,
    "",
    `- Status: ${finding.status.replaceAll("_", " ")}`,
    `- Severity: ${finding.severity}`,
    `- Page: \`${pagePath(finding.page_url)}\``,
    `- Expected: ${line(finding.expected)}`,
    `- What happened: ${line(finding.actual)}`,
    `- Rule: ${line(finding.source)}`,
    ...(finding.reproduction_steps?.length
      ? [
          "",
          "Steps:",
          "",
          ...finding.reproduction_steps.map(
            (step, i) => `${i + 1}. ${line(step)}`,
          ),
        ]
      : []),
    "",
  ];
}

/** The same facts as the report page, for a pull request or a ticket. */
export function reportMarkdown(run: RunSummary, report: RunReport) {
  const findings = report.findings ?? [];
  const verified = findings.filter((item) => item.status === "verified");
  const others = findings.filter((item) => item.status !== "verified");
  const coverage = report.coverage ?? {};
  return [
    `# BugPilot report: ${line(run.project_name)}`,
    "",
    `- Goal: ${line(run.objective)}`,
    `- Address: ${run.project_url}`,
    `- Started: ${run.created_at}`,
    `- Result: ${run.status.replaceAll("_", " ")}`,
    `- Duration: ${formatDuration(report.elapsed_seconds ?? 0)}`,
    `- Model cost, upper estimate: ${formatUsd(report.estimated_cost_usd ?? 0)}`,
    "",
    "## Coverage",
    "",
    `- ${plural(coverage.pages_discovered ?? 0, "page")} found, ${coverage.pages_audited ?? 0} checked`,
    `- ${plural(coverage.forms_discovered ?? 0, "form")} found, ${coverage.forms_with_executed_scenarios ?? 0} tested`,
    `- ${coverage.datasets_attempted ?? 0} of ${plural(coverage.datasets_generated ?? 0, "prepared test")} run`,
    "",
    `## Verified bugs (${verified.length})`,
    "",
    ...(verified.length ? verified.flatMap(section) : ["None.", ""]),
    `## Not verified (${others.length})`,
    "",
    ...(others.length ? others.flatMap(section) : ["None.", ""]),
    "## Limits of this run",
    "",
    ...(report.limitations ?? []).map((item) => `- ${line(item)}`),
    "",
  ].join("\n");
}
