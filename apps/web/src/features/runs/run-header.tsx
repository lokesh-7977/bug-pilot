import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { Pause, Play, Square } from "lucide-react";
import { useState } from "react";
import { api, unwrap } from "~/shared/api/client";
import type { RunEvent } from "~/shared/api/stream";
import {
  formatClock,
  formatDuration,
  hostOf,
  pagePath,
  parseDate,
  plural,
} from "~/shared/lib/format";
import { useNow } from "~/shared/lib/hooks";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import { Notice, PageHeader } from "~/shared/ui/layout";
import {
  ActivityGlyph,
  SegmentBar,
  StatusIcon,
  statusLook,
} from "~/shared/ui/status";
import { Time } from "~/shared/ui/time";
import { toastError } from "~/shared/ui/toast";
import { explainError } from "./explain-error";
import { progressOf, type RunModel } from "./model";
import { isLive, isMoving, type RunSummary, refreshRuns } from "./queries";
import { RunAgain } from "./run-again";
import { signInGap, signInOf } from "./sign-in";

type Action = "pause" | "resume" | "cancel";

export function RunHeader({ run }: { run: RunSummary }) {
  const client = useQueryClient();
  const [stopping, setStopping] = useState(false);
  const control = useMutation({
    mutationFn: (action: Action) =>
      unwrap(
        api.POST(`/runs/{run_id}/${action}`, {
          params: { path: { run_id: run.id } },
        }),
      ),
    onSettled: () => refreshRuns(client),
    onError: toastError,
    onSuccess: () => setStopping(false),
  });
  const busy = (action: Action) =>
    control.isPending && control.variables === action;

  return (
    <>
      <PageHeader
        title={
          <>
            Run: <Time value={run.created_at} />
          </>
        }
        description={
          <>
            <span className="[overflow-wrap:anywhere]">{run.objective}</span>
            <span className="block text-sm text-ink-3">
              On{" "}
              <Link
                to="/projects/$projectId"
                params={{ projectId: run.project_id }}
                className="text-ink-2 underline underline-offset-4 hover:text-ink"
              >
                {run.project_name}
              </Link>{" "}
              at {hostOf(run.project_url)}
            </span>
          </>
        }
        actions={
          !isLive(run.status) ? (
            <RunAgain run={run} />
          ) : (
            <>
              {run.status === "paused" ? (
                <Button
                  needs="run"
                  tone="solid"
                  pending={busy("resume")}
                  onClick={() => control.mutate("resume")}
                >
                  {!busy("resume") && <Play aria-hidden />}
                  Resume
                </Button>
              ) : (
                <Button
                  needs="run"
                  pending={busy("pause")}
                  disabled={!["queued", "running"].includes(run.status)}
                  onClick={() => control.mutate("pause")}
                >
                  {!busy("pause") && <Pause aria-hidden />}
                  Pause
                </Button>
              )}
              <Button
                needs="run"
                disabled={run.status === "cancel_requested"}
                onClick={() => setStopping(true)}
              >
                <Square aria-hidden />
                Stop
              </Button>
            </>
          )
        }
      />
      <ConfirmDialog
        open={stopping}
        onOpenChange={setStopping}
        title="Stop this run?"
        description="It ends after the current step. What it found so far is kept, but it cannot continue later. To continue later, pause it instead."
        action="Stop run"
        pending={busy("cancel")}
        onConfirm={() => control.mutate("cancel")}
      />
    </>
  );
}

/** Seconds of work so far, not counting time spent paused. */
function clockOf(events: RunEvent[]) {
  let worked = 0;
  let since: number | null = null;
  for (const event of events) {
    if (event.kind === "paused") {
      worked = Number(event.payload.elapsed_seconds) || worked;
      since = null;
    } else {
      since ??= parseDate(event.created_at).getTime();
    }
  }
  return { worked, since };
}

function stepOf(model: RunModel, run: RunSummary, asking: boolean) {
  if (run.status === "queued") return "Waiting for a free worker";
  if (run.status === "pause_requested")
    return "Finishing the current step first";
  if (run.status === "cancel_requested")
    return "Finishing the current step first";
  if (asking) return "Waiting for you to sign in on the Live tab";
  if (!model.discovered || model.opening) {
    return model.opening
      ? `Looking around: ${pagePath(model.opening.page_url)} (${plural(model.opening.number, "page")} opened, ${model.opening.waiting} waiting)`
      : "Opening the site and looking around";
  }
  if (model.current) {
    const test = model.datasets.find(
      (item) => item.id === model.current?.datasetId,
    );
    const verb =
      model.current.phase === "verifying" ? "Checking again" : "Testing";
    const active = model.workflows.find((item) => item.status === "running");
    const title = test?.title ?? model.current.title;
    return [active?.name, title ? `${verb}: ${title}` : verb]
      .filter(Boolean)
      .join(". ");
  }
  if (model.auditedPages.size) {
    return `Checking pages, last ${pagePath([...model.auditedPages].at(-1))}`;
  }
  return run.submits_forms ? "Choosing the next test" : "Checking pages";
}

const ENDED: Partial<Record<RunSummary["status"], string>> = {
  budget_exhausted:
    "It reached one of its limits before it was done. Results so far are kept.",
  interrupted:
    "The worker stopped in the middle of this run. It was not repeated automatically.",
  cancelled: "Someone stopped it. Results so far are kept.",
};

export function RunProgress({
  run,
  model,
  events,
  connection,
}: {
  run: RunSummary;
  model: RunModel;
  events: RunEvent[];
  connection: "open" | "retrying" | "closed";
}) {
  const moving = isMoving(run.status);
  const now = useNow(moving ? 1000 : null);
  const { unit, done, total, segments } = progressOf(model, run);
  const clock = clockOf(events);
  const signIn = signInOf(events);
  const gap = signInGap(signIn);
  const seconds =
    run.elapsed_seconds !== null && !moving
      ? run.elapsed_seconds
      : clock.worked + (clock.since && moving ? (now - clock.since) / 1000 : 0);
  const bugs = model.findings.filter(
    (item) => item.status === "verified",
  ).length;
  const found = [
    ...segments
      .filter((item) => item.count > 0)
      .map((item) => `${item.count} ${item.label}`),
    plural(bugs, "verified bug"),
  ].join(", ");
  const explanation = run.error ? explainError(run.error) : ENDED[run.status];

  return (
    <div className="grid gap-3">
      <div className="flex flex-wrap items-center gap-x-5 gap-y-2.5 rounded-lg bg-surface px-4 py-3 shadow-raised">
        <div className="flex min-w-0 items-center gap-2.5" role="status">
          {moving && run.status !== "queued" ? (
            <ActivityGlyph />
          ) : (
            <StatusIcon status={run.status} />
          )}
          <span className="font-medium">{statusLook(run.status).label}</span>
          <span className="truncate text-ink-2">
            {moving
              ? stepOf(model, run, Boolean(signIn && !signIn.result))
              : found}
          </span>
        </div>
        <SegmentBar
          segments={segments}
          total={total}
          active={moving}
          className="order-last min-w-40 basis-full sm:order-none sm:flex-1 sm:basis-40"
        />
        <div className="ml-auto flex items-center gap-5 font-mono text-sm">
          {total > 0 && (
            <span>
              <span className="font-medium">{done}</span>
              <span className="text-ink-3">
                /{total}
                <span className="sr-only"> {plural(total, unit)}</span>
              </span>
            </span>
          )}
          {(clock.since !== null || run.elapsed_seconds !== null) && (
            <span className="text-ink-3">
              <span className="sr-only">Time worked: </span>
              {moving ? formatClock(seconds) : formatDuration(seconds)}
            </span>
          )}
        </div>
      </div>
      {connection === "retrying" && moving && (
        <Notice tone="warning" role="status">
          Live updates are interrupted. Reconnecting; the run itself continues.
        </Notice>
      )}
      {gap && <Notice tone="warning">{gap}</Notice>}
      {explanation && !moving && (
        <Notice tone={run.status === "failed" ? "error" : "warning"}>
          {explanation}
        </Notice>
      )}
    </div>
  );
}
