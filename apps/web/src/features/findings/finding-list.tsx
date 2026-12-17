import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { SearchCheck } from "lucide-react";
import { humanize, pagePath, plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import {
  EmptyState,
  Notice,
  Panel,
  Skeleton,
  Table,
  Td,
  Th,
} from "~/shared/ui/layout";
import { SeverityMark, Status } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { type FindingFilters, findingsQuery } from "./queries";
import { stageLabel } from "./work-panel";

export function FindingList({
  filters,
  filtered = false,
}: {
  filters: FindingFilters;
  filtered?: boolean;
}) {
  const findings = useInfiniteQuery(findingsQuery(filters));
  if (findings.isPending) return <Skeleton className="h-60" />;
  if (findings.error)
    return <Notice tone="error">{findings.error.message}</Notice>;
  const items = findings.data.pages.flat();

  return (
    <>
      <Panel>
        {items.length === 0 ? (
          <EmptyState
            icon={SearchCheck}
            title={
              filtered ? "No findings match these filters" : "No findings yet"
            }
          >
            {filtered ? "Try fewer filters." : "They appear here after a run."}
          </EmptyState>
        ) : (
          <Table>
            <thead>
              <tr>
                <Th>Finding</Th>
                <Th>Status</Th>
                <Th className="hidden md:table-cell">Severity</Th>
                {!filters.project_id && (
                  <Th className="hidden md:table-cell">Project</Th>
                )}
                <Th className="hidden md:table-cell">Last seen</Th>
              </tr>
            </thead>
            <tbody>
              {items.map((item) => (
                <tr key={item.id} className="hover:bg-tint/50">
                  <Td className="sm:min-w-72">
                    <Link
                      to="/findings/$findingId"
                      params={{ findingId: item.id }}
                      className="font-medium underline-offset-4 hover:underline"
                    >
                      {item.title}
                    </Link>
                    <span className="flex flex-wrap gap-x-3 text-sm text-ink-3">
                      {humanize(item.category)}
                      <span className="font-mono text-xs leading-5">
                        {pagePath(item.page_url)}
                      </span>
                      {item.case_id && <span>Has a test</span>}
                    </span>
                  </Td>
                  <Td>
                    <Status status={item.status} />
                    {item.stage !== "open" && item.stage !== "closed" && (
                      <span className="block text-sm text-ink-3">
                        {stageLabel(item.stage)}
                        {item.assignee && `, ${item.assignee}`}
                      </span>
                    )}
                  </Td>
                  <Td className="hidden md:table-cell">
                    <SeverityMark severity={item.severity} />
                  </Td>
                  {!filters.project_id && (
                    <Td className="hidden text-ink-2 md:table-cell">
                      {item.project_name}
                    </Td>
                  )}
                  <Td className="hidden whitespace-nowrap text-ink-2 md:table-cell">
                    <Time value={item.last_seen} relative />
                    <span className="block text-sm text-ink-3">
                      {plural(item.occurrences, "time")}
                    </span>
                  </Td>
                </tr>
              ))}
            </tbody>
          </Table>
        )}
      </Panel>
      {findings.hasNextPage && (
        <Button
          className="justify-self-center"
          pending={findings.isFetchingNextPage}
          onClick={() => findings.fetchNextPage()}
        >
          Show more
        </Button>
      )}
    </>
  );
}
