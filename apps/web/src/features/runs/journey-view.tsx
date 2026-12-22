import { useQuery } from "@tanstack/react-query";
import { Link } from "@tanstack/react-router";
import { useRef } from "react";
import { EvidenceFiles, Recording } from "~/features/tests/evidence";
import { cn } from "~/shared/lib/cn";
import { formatDuration, formatUsd, humanize } from "~/shared/lib/format";
import { buttonStyle } from "~/shared/ui/button";
import { Notice, Page, Panel, PanelHeader } from "~/shared/ui/layout";
import { ActivityGlyph, StatusIcon, statusLook } from "~/shared/ui/status";
import { explainError } from "./explain-error";
import { LiveBrowser } from "./live-browser";
import { isMoving, type RunSummary, reportQuery } from "./queries";
import { RunHeader } from "./run-header";
import { signInGap, signInOf } from "./sign-in";
import { SignInPanel, useHands } from "./sign-in-panel";
import { Shot } from "./test-detail";
import { useRunEvents } from "./use-run-model";

type Step = { action: string; why: string; problem: string };

const OUTCOMES: Record<
  string,
  { status: string; title: string; text?: string }
> = {
  reached: {
    status: "passed",
    title: "Goal reached",
    text: "The same steps worked again in a new browser, so they were saved as a draft test. Read it, then approve it.",
  },
  reached_once: {
    status: "inconclusive",
    title: "Goal reached once, but not again",
  },
  not_reached: { status: "inconclusive", title: "Goal not reached" },
  stopped: { status: "blocked", title: "Stopped early" },
  cancelled: { status: "cancelled", title: "Someone stopped it" },
};

/** An AI model trying to reach a goal, step by step. */
export function JourneyView({ run }: { run: RunSummary }) {
  const moving = isMoving(run.status);
  const { events, connection } = useRunEvents(run.id);
  const { data: report } = useQuery({
    ...reportQuery(run.id),
    enabled: !moving,
  });
  const signIn = signInOf(events);
  const asking = moving && signIn && !signIn.result ? signIn : undefined;
  const gap = signInGap(signIn);
  const { act, lost } = useHands(run.id);
  const video = useRef<HTMLVideoElement>(null);
  const journey = report?.journey;
  const steps =
    journey?.steps ??
    events
      .filter((event) => event.kind === "journey_step")
      .map((event) => event.payload as Step);
  const outcome = journey?.outcome ? OUTCOMES[journey.outcome] : undefined;

  return (
    <Page className="max-w-none gap-5">
      <RunHeader run={run} />
      <div
        role="status"
        className="flex flex-wrap items-center gap-x-5 gap-y-2 rounded-lg bg-surface px-4 py-3 shadow-raised"
      >
        <span className="flex items-center gap-2.5 font-medium">
          {moving && run.status !== "queued" ? (
            <ActivityGlyph />
          ) : (
            <StatusIcon status={outcome?.status ?? run.status} />
          )}
          {outcome?.title ?? statusLook(run.status).label}
        </span>
        <span className="text-ink-2">
          {steps.length} {steps.length === 1 ? "step" : "steps"} tried
          {report &&
            `, ${formatDuration(report.elapsed_seconds ?? 0)}, up to ${formatUsd(report.estimated_cost_usd ?? 0)} with ${report.model}`}
        </span>
        {journey?.case_id && (
          <Link
            to="/tests/$testId"
            params={{ testId: journey.case_id }}
            className={buttonStyle({
              tone: "solid",
              size: "sm",
              className: "ml-auto",
            })}
          >
            Open the draft test
          </Link>
        )}
      </div>
      {connection === "retrying" && moving && (
        <Notice tone="warning" role="status">
          Live updates are interrupted. Reconnecting; the run itself continues.
        </Notice>
      )}
      {run.error ? (
        <Notice tone="error">{explainError(run.error)}</Notice>
      ) : (
        (outcome?.text || journey?.reason) && (
          <Notice>
            {journey?.reason}
            {outcome?.text && (
              <span className="block text-ink-2">{outcome.text}</span>
            )}
          </Notice>
        )
      )}
      {gap && <Notice tone="warning">{gap}</Notice>}
      <div
        className={cn(
          "grid items-start gap-6",
          asking ? "lg:grid-cols-[21rem_minmax(0,1fr)]" : "lg:grid-cols-2",
        )}
      >
        {asking && (
          <Panel>
            <SignInPanel runId={run.id} state={asking} lost={lost} />
          </Panel>
        )}
        <Panel className={asking && "hidden"}>
          <PanelHeader
            title="What it tried"
            description="The reasons are the model's own words. They are not facts about the site."
          />
          {steps.length === 0 ? (
            <p className="p-4 text-ink-2">
              {moving ? "Opening the site." : "It did nothing."}
            </p>
          ) : (
            <ol className="grid gap-3 p-4">
              {steps.map((step, index) => (
                <li
                  // biome-ignore lint/suspicious/noArrayIndexKey: steps are a fixed sequence
                  key={index}
                  className="flex gap-2.5"
                >
                  <StatusIcon
                    status={step.problem ? "blocked" : "passed"}
                    className="mt-0.5"
                  />
                  <span className="grid min-w-0 [overflow-wrap:anywhere]">
                    <span className="font-medium">{humanize(step.action)}</span>
                    <span className="text-ink-2">{step.why}</span>
                    {step.problem && (
                      <span className="text-sm text-ink-3">
                        Did not work: {step.problem}
                      </span>
                    )}
                  </span>
                </li>
              ))}
            </ol>
          )}
        </Panel>
        {moving && (
          <Panel>
            <LiveBrowser
              runId={run.id}
              queued={run.status === "queued"}
              act={asking && act}
              className="h-[32rem]"
            />
          </Panel>
        )}
        {journey && (
          <div className="grid gap-6">
            {(journey.video || journey.screenshot) && (
              <Panel className="grid gap-4 p-4">
                {journey.video && (
                  <Recording
                    runId={run.id}
                    name={journey.video}
                    video={video}
                    note="Recording of the browser."
                  />
                )}
                {journey.screenshot && (
                  <Shot
                    runId={run.id}
                    name={journey.screenshot}
                    alt="The page at the end"
                  />
                )}
                <EvidenceFiles
                  runId={run.id}
                  files={[["Video", journey.video]]}
                />
              </Panel>
            )}
            {Boolean(journey.checked_again?.length) && (
              <Panel>
                <PanelHeader
                  title="Repeated in a new browser"
                  description="Without the model, to see whether the steps work on their own."
                />
                <ol className="grid gap-2 p-4">
                  {journey.checked_again?.map((step, index) => (
                    // biome-ignore lint/suspicious/noArrayIndexKey: steps are a fixed sequence
                    <li key={index} className="flex gap-2.5">
                      <StatusIcon
                        status={step.status ?? ""}
                        className="mt-0.5"
                      />
                      <span className="min-w-0 [overflow-wrap:anywhere]">
                        {step.name}
                        {step.message && (
                          <span className="block text-ink-2">
                            {step.message}
                          </span>
                        )}
                      </span>
                    </li>
                  ))}
                </ol>
              </Panel>
            )}
          </div>
        )}
      </div>
    </Page>
  );
}
