import { History } from "lucide-react";
import type { RunEvent } from "~/shared/api/stream";
import { parseDate } from "~/shared/lib/format";
import { EmptyState, Panel } from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { describeEvent } from "./describe-event";
import type { RunModel } from "./model";

const clock = new Intl.DateTimeFormat("en-US", { timeStyle: "medium" });

/** Newest first, so what is happening now is always at the top. */
export function ActivityView({
  events,
  model,
}: {
  events: RunEvent[];
  model: RunModel;
}) {
  const lines = events
    .flatMap((event) => {
      const line = describeEvent(event, model);
      return line ? [{ ...line, id: event.id, at: event.created_at }] : [];
    })
    .reverse();

  return (
    <Panel className="max-w-4xl">
      {lines.length === 0 ? (
        <EmptyState icon={History} title="Nothing has happened yet">
          Steps are listed here while the run works.
        </EmptyState>
      ) : (
        <ol className="px-4 py-2">
          {lines.map((line) => (
            <li
              key={line.id}
              className="grid grid-cols-[5.5rem_1rem_minmax(0,1fr)] gap-x-3 border-t border-line py-2.5 first:border-t-0"
            >
              <time
                dateTime={line.at}
                className="font-mono text-xs leading-5 text-ink-3"
              >
                {clock.format(parseDate(line.at))}
              </time>
              <span className="pt-0.5">
                {line.status ? (
                  <StatusIcon status={line.status} />
                ) : (
                  <span
                    aria-hidden
                    className="mx-auto mt-[5px] block size-1.5 rounded-full bg-idle"
                  />
                )}
              </span>
              <span className="min-w-0 [overflow-wrap:anywhere]">
                {line.title}
                {line.detail && (
                  <span className="line-clamp-3 block text-sm text-ink-3">
                    {line.detail}
                  </span>
                )}
              </span>
            </li>
          ))}
        </ol>
      )}
    </Panel>
  );
}
