import { useInfiniteQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { formatMilliseconds } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { Notice, Skeleton } from "~/shared/ui/layout";
import { StatusIcon } from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { historyQuery, type Step } from "./queries";

const VERBS: Record<string, string> = {
  open_address: "Opened the address of",
  open_link: "Followed the link",
  open_control: "Clicked",
  enter: "Typed into",
};

/** What was done, step by step. It is never changed afterwards. */
export function NavigationHistory({
  projectId,
  runId,
}: {
  projectId: string;
  runId?: string;
}) {
  const history = useInfiniteQuery(historyQuery(projectId, runId));
  if (history.isPending) return <Skeleton className="m-4 h-60" />;
  if (history.error)
    return (
      <Notice tone="error" className="m-4">
        {history.error.message}
      </Notice>
    );
  const steps = history.data.pages.flat();
  if (steps.length === 0)
    return <p className="px-4 py-10 text-center text-ink-2">No steps yet.</p>;
  return (
    <div>
      <ol className="px-4 py-2">
        {steps.map((step) => (
          <StepRow key={step.id} step={step} showRun={!runId} />
        ))}
      </ol>
      {history.hasNextPage && (
        <div className="border-t border-line px-4 py-3">
          <Button
            tone="ghost"
            pending={history.isFetchingNextPage}
            onClick={() => history.fetchNextPage()}
          >
            Show earlier steps
          </Button>
        </div>
      )}
    </div>
  );
}

function StepRow({ step, showRun }: { step: Step; showRun: boolean }) {
  const reached = step.result === "reached";
  return (
    <li className="grid grid-cols-[7.5rem_1rem_minmax(0,1fr)] gap-x-3 border-t border-line py-2.5 first:border-t-0">
      <span className="text-sm text-ink-3">
        <Time value={step.at} />
      </span>
      <StatusIcon status={reached ? "passed" : "failed"} className="mt-0.5" />
      <span className="min-w-0 [overflow-wrap:anywhere]">
        {step.action === "open_address"
          ? `${VERBS.open_address} ${step.target || step.name}`
          : `${VERBS[step.action] ?? step.action} “${step.name}”`}
        <span className="block text-sm text-ink-3">
          {step.action !== "open_address" &&
            `${step.source} to ${reached ? step.target : "nowhere"}, `}
          {reached
            ? step.replayable
              ? "can be repeated"
              : "is not repeated without a test"
            : step.reason || "it did not work"}
          {step.duration_ms > 0 && `, ${formatMilliseconds(step.duration_ms)}`}
          {showRun && (
            <>
              {", "}
              <Link
                to="/runs/$runId"
                params={{ runId: step.run_id }}
                className="underline underline-offset-4"
              >
                run
              </Link>
            </>
          )}
        </span>
      </span>
    </li>
  );
}
