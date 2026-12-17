import { useQuery } from "@tanstack/react-query";
import { RotateCcw } from "lucide-react";
import { plural } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Notice, Panel, PanelHeader, Skeleton } from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { systemStatusQuery } from "./queries";

/** Asks the running parts, so a green mark means that they answered just now. */
export function SystemStatusPanel() {
  const status = useQuery(systemStatusQuery);
  const { data } = status;
  const rows: [ok: boolean, name: string, text: string][] = data
    ? [
        [
          data.database,
          "Database",
          data.database ? "Answers" : "Does not answer. Is PostgreSQL running?",
        ],
        [
          data.queue,
          "Job queue",
          data.queue ? "Answers" : "Does not answer. Is Redis running?",
        ],
        [
          data.workers > 0,
          "Workers",
          data.workers
            ? `${plural(data.workers, "worker")} ready`
            : "None answered. Runs wait until one is started with docker compose up -d worker.",
        ],
        [
          Boolean(data.browser),
          "Browser",
          data.browser
            ? `Chromium ${data.browser}`
            : data.workers
              ? "The worker could not start Chromium"
              : "Known when a worker answers",
        ],
        [
          data.document_search,
          "Document search",
          data.document_search
            ? "Answers"
            : "Does not answer. Runs still work, without your documents.",
        ],
      ]
    : [];
  return (
    <Panel>
      <PanelHeader title="What is running">
        <Button
          size="sm"
          pending={status.isFetching}
          onClick={() => status.refetch()}
        >
          {!status.isFetching && <RotateCcw aria-hidden />}
          Check again
        </Button>
      </PanelHeader>
      {status.isPending && <Skeleton className="m-4 h-32" />}
      {status.error && (
        <Notice tone="error" className="m-4">
          {status.error.message}
        </Notice>
      )}
      <ul>
        {rows.map(([ok, name, text]) => (
          <li
            key={name}
            className="flex gap-3 border-t border-line px-4 py-2.5 first:border-t-0"
          >
            <StatusIcon status={ok ? "passed" : "failed"} className="mt-0.5" />
            <span className="w-32 shrink-0 font-medium">{name}</span>
            <span className="min-w-0 text-ink-2">{text}</span>
          </li>
        ))}
      </ul>
    </Panel>
  );
}
