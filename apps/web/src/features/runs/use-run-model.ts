import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { type RunEvent, readRunEvents } from "~/shared/api/stream";
import { modelFromEvents, modelFromReport } from "./model";
import {
  eventsKey,
  isMoving,
  type RunSummary,
  refreshRuns,
  reportQuery,
} from "./queries";

const RETRY_DELAYS = [1000, 2000, 5000, 10_000];
/** Events after which the stored status or the finding counts have changed. */
const MILESTONES = new Set(["finding", "paused", "completed"]);

/**
 * Keep the run's events in the query cache, so every component reads one copy and a page that
 * opens again continues after the last event it has instead of starting over.
 */
export function useRunEvents(runId: string) {
  const client = useQueryClient();
  const [connection, setConnection] = useState<"open" | "retrying" | "closed">(
    "open",
  );
  const { data: events } = useQuery<RunEvent[]>({
    queryKey: eventsKey(runId),
    queryFn: () => client.getQueryData<RunEvent[]>(eventsKey(runId)) ?? [],
    initialData: [],
    staleTime: Number.POSITIVE_INFINITY,
  });

  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    const last = () =>
      client.getQueryData<RunEvent[]>(eventsKey(runId))?.at(-1)?.id ?? 0;
    const wait = (ms: number) =>
      new Promise<void>((resolve) => {
        const timer = setTimeout(resolve, ms);
        signal.addEventListener("abort", () => {
          clearTimeout(timer);
          resolve();
        });
      });

    async function follow() {
      let failures = 0;
      while (!signal.aborted) {
        try {
          await readRunEvents(runId, last(), signal, (received) => {
            failures = 0;
            setConnection("open");
            // The first event means a worker took the run, so it is no longer queued.
            const statusChanged =
              last() === 0 ||
              received.some((event) => MILESTONES.has(event.kind));
            client.setQueryData<RunEvent[]>(eventsKey(runId), (known = []) => {
              const after = known.at(-1)?.id ?? 0;
              return [
                ...known,
                ...received.filter((event) => event.id > after),
              ];
            });
            if (statusChanged) void refreshRuns(client);
          });
          // The server only closes the stream once the run has ended.
          if (!signal.aborted) {
            setConnection("closed");
            void refreshRuns(client);
          }
          return;
        } catch {
          if (signal.aborted) return;
          setConnection("retrying");
          await wait(
            RETRY_DELAYS[Math.min(failures++, RETRY_DELAYS.length - 1)] ??
              10_000,
          );
        }
      }
    }
    void follow();
    return () => controller.abort();
  }, [client, runId]);

  return { events, connection };
}

export function useRunModel(run: RunSummary) {
  const { events, connection } = useRunEvents(run.id);
  const moving = isMoving(run.status);
  const { data: report } = useQuery({
    ...reportQuery(run.id),
    enabled: !moving,
  });
  const model = useMemo(
    () =>
      !moving && report?.status
        ? modelFromReport(report)
        : modelFromEvents(events),
    [moving, report, events],
  );
  return { model, report: moving ? undefined : report, events, connection };
}
