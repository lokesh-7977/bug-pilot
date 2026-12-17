import { Link } from "@tanstack/react-router";
import { hostOf, plural } from "~/shared/lib/format";
import { Table, Td, Th } from "~/shared/ui/layout";
import { type Segment, SegmentBar, Status } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { outcomeOf, type RunSummary } from "./queries";

export function testSegments(run: RunSummary): {
  total: number;
  segments: Segment[];
} {
  const { total: _planned, flaky: _flaky, ...results } = run.tests ?? {};
  const counts = run.kind === "tests" ? results : run.scenarios;
  const passed = counts.passed ?? 0;
  const failed = counts.failed ?? 0;
  const total = Object.values(counts).reduce((sum, value) => sum + value, 0);
  return {
    total,
    segments: [
      { tone: "pass", count: passed, label: "passed" },
      { tone: "fail", count: failed, label: "failed" },
      { tone: "blocked", count: total - passed - failed, label: "unclear" },
    ],
  };
}

export function RunTable({
  runs,
  showProject = true,
}: {
  runs: RunSummary[];
  showProject?: boolean;
}) {
  return (
    <Table>
      <thead>
        <tr>
          <Th>Goal</Th>
          <Th>Status</Th>
          <Th className="hidden md:table-cell">Tests</Th>
          <Th className="hidden md:table-cell">Verified bugs</Th>
          <Th className="hidden md:table-cell">Started</Th>
        </tr>
      </thead>
      <tbody>
        {runs.map((run) => {
          const { total, segments } = testSegments(run);
          const verified = run.findings.filter(
            (item) => item.status === "verified",
          ).length;
          return (
            <tr key={run.id} className="hover:bg-tint/50">
              <Td className="max-w-md sm:min-w-64">
                <Link
                  to="/runs/$runId"
                  params={{ runId: run.id }}
                  className="line-clamp-2 font-medium underline-offset-4 hover:underline"
                >
                  {run.objective}
                </Link>
                {showProject && (
                  <span className="text-sm text-ink-3">
                    {run.project_name} at {hostOf(run.project_url)}
                  </span>
                )}
              </Td>
              <Td>
                <Status status={outcomeOf(run)} />
              </Td>
              <Td className="hidden min-w-32 md:table-cell">
                {total > 0 ? (
                  <div className="grid gap-1.5">
                    <span className="whitespace-nowrap">
                      {segments
                        .filter((item) => item.count)
                        .map((item) => `${item.count} ${item.label}`)
                        .join(", ")}
                    </span>
                    <SegmentBar
                      segments={segments}
                      total={total}
                      className="w-28"
                    />
                  </div>
                ) : (
                  <span className="text-ink-3">
                    {run.kind === "journey"
                      ? "AI journey"
                      : run.submits_forms || run.kind === "tests"
                        ? "None yet"
                        : "Page checks only"}
                  </span>
                )}
              </Td>
              <Td className="hidden md:table-cell">
                {verified ? (
                  <Link
                    to="/runs/$runId"
                    params={{ runId: run.id }}
                    search={{ view: "findings" }}
                    className="font-medium underline-offset-4 hover:underline"
                  >
                    {plural(verified, "bug")}
                  </Link>
                ) : (
                  <span className="text-ink-3">None</span>
                )}
              </Td>
              <Td className="hidden whitespace-nowrap text-ink-2 md:table-cell">
                <Time value={run.created_at} relative />
              </Td>
            </tr>
          );
        })}
      </tbody>
    </Table>
  );
}
