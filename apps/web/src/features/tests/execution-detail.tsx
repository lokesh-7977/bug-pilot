import { useRef } from "react";
import { Shot } from "~/features/runs/test-detail";
import { NEEDS_WORK, TestPromptButton } from "~/features/runs/test-prompt";
import { formatMilliseconds, humanize } from "~/shared/lib/format";
import { Code, Notice } from "~/shared/ui/layout";
import { StatusIcon, statusLook } from "~/shared/ui/status";
import { EvidenceFiles, Recording, RequestLog } from "./evidence";
import type { Execution } from "./queries";

type Check = {
  name: string;
  passed: boolean;
  expected?: unknown;
  actual?: unknown;
};
type Step = {
  name: string;
  status: string;
  message?: string;
  duration_ms?: number;
  /** Since the recording began. */
  at_ms?: number;
  checks?: Check[];
  request?: {
    method: string;
    url: string;
    headers: Record<string, string>;
    body: unknown;
  };
  response?: {
    status: number;
    headers: Record<string, string>;
    body: unknown;
  };
};
type Detail = {
  reason?: string;
  steps?: Step[];
  notes?: string[];
  screenshot?: string;
  screenshots?: string[];
  pictures?: string[];
  /** The end of the test, with the element of the last step outlined. */
  marked?: string;
  video?: string;
  trace?: string;
  log?: string;
  console_errors?: string[];
  http_errors?: string[];
};

const show = (value: unknown) =>
  typeof value === "string" ? value : JSON.stringify(value, null, 2);

const Block = ({ title, value }: { title: string; value: unknown }) =>
  value === null || value === undefined || value === "" ? null : (
    <div className="grid gap-1">
      <p className="text-sm text-ink-3">{title}</p>
      <pre className="max-h-72 overflow-auto rounded-sm bg-tint p-3 font-mono text-sm">
        {show(value)}
      </pre>
    </div>
  );

/** One result: every step, every check and the proof. */
export function ExecutionDetail({ result }: { result: Execution }) {
  const detail = result.detail as Detail;
  const video = useRef<HTMLVideoElement>(null);
  const jump = (ms: number) => {
    if (!video.current) return;
    video.current.currentTime = ms / 1000;
    video.current.scrollIntoView({ block: "nearest" });
  };
  const shots = detail.screenshots?.length
    ? detail.screenshots
    : (detail.marked ?? detail.screenshot)
      ? [(detail.marked ?? detail.screenshot) as string]
      : [];
  const errors = [
    ...(detail.console_errors ?? []),
    ...(detail.http_errors ?? []),
  ];
  return (
    <div className="grid gap-4">
      {detail.reason && (
        <Notice tone={result.status === "failed" ? "error" : "warning"}>
          {detail.reason}
        </Notice>
      )}
      {NEEDS_WORK.includes(result.status) && (
        <div>
          <TestPromptButton runId={result.run_id} testId={result.case_id} />
        </div>
      )}
      {detail.notes?.map((note) => (
        <Notice key={note}>{note}</Notice>
      ))}
      {detail.steps && detail.steps.length > 0 && (
        <ol className="grid gap-2.5">
          {detail.steps.map((step, index) => (
            // biome-ignore lint/suspicious/noArrayIndexKey: steps are a fixed sequence
            <li key={index} className="flex gap-2.5">
              <StatusIcon status={step.status} className="mt-0.5" />
              <div className="grid min-w-0 flex-1 gap-1.5">
                <span className="flex justify-between gap-4">
                  <span className="[overflow-wrap:anywhere]">
                    <span className="sr-only">
                      {statusLook(step.status).label}:{" "}
                    </span>
                    {step.name}
                  </span>
                  {step.duration_ms !== undefined && (
                    <span className="flex shrink-0 gap-3 font-mono text-sm text-ink-3">
                      {detail.video && step.at_ms !== undefined && (
                        <button
                          type="button"
                          className="underline underline-offset-4 hover:text-ink"
                          aria-label={`Show “${step.name}” in the recording`}
                          onClick={() => jump(step.at_ms ?? 0)}
                        >
                          {(step.at_ms / 1000).toFixed(1)} s
                        </button>
                      )}
                      {formatMilliseconds(step.duration_ms)}
                    </span>
                  )}
                </span>
                {step.message && (
                  <span className="text-ink-2 [overflow-wrap:anywhere]">
                    {step.message}
                  </span>
                )}
                {step.checks && step.checks.length > 0 && (
                  <ul className="grid gap-1.5">
                    {step.checks.map((check) => (
                      <li key={check.name} className="flex gap-2 text-sm">
                        <StatusIcon
                          status={check.passed ? "passed" : "failed"}
                          className="mt-0.5 size-3.5"
                        />
                        <span className="min-w-0 [overflow-wrap:anywhere]">
                          {check.name} {show(check.expected)}
                          {!check.passed && (
                            <>
                              , got <Code>{show(check.actual)}</Code>
                            </>
                          )}
                        </span>
                      </li>
                    ))}
                  </ul>
                )}
                {step.request && (
                  <details>
                    <summary className="cursor-pointer text-sm text-ink-2">
                      Request and answer
                      {step.response && ` (${step.response.status})`}
                    </summary>
                    <div className="mt-2 grid gap-3">
                      <Code>
                        {step.request.method} {step.request.url}
                      </Code>
                      <Block title="Sent" value={step.request.body} />
                      <Block
                        title="Request headers"
                        value={step.request.headers}
                      />
                      <Block title="Answer" value={step.response?.body} />
                      <Block
                        title="Answer headers"
                        value={step.response?.headers}
                      />
                    </div>
                  </details>
                )}
              </div>
            </li>
          ))}
        </ol>
      )}
      {detail.video && (
        <Recording runId={result.run_id} name={detail.video} video={video} />
      )}
      {detail.log && (
        <details>
          <summary className="cursor-pointer text-sm text-ink-2">
            Requests and console messages
          </summary>
          <div className="mt-2">
            <RequestLog runId={result.run_id} name={detail.log} />
          </div>
        </details>
      )}
      {errors.length > 0 && (
        <details>
          <summary className="cursor-pointer text-sm text-ink-2">
            Errors the page reported ({errors.length})
          </summary>
          <ul className="mt-2 grid gap-1 font-mono text-sm">
            {errors.map((error, index) => (
              // biome-ignore lint/suspicious/noArrayIndexKey: the same error can occur twice
              <li key={index} className="[overflow-wrap:anywhere]">
                {error}
              </li>
            ))}
          </ul>
        </details>
      )}
      {(shots.length > 0 || Boolean(detail.pictures?.length)) && (
        <div className="grid gap-4 sm:grid-cols-2">
          {[...shots, ...(detail.pictures ?? [])].map((name, index) => {
            const caption =
              index < shots.length
                ? shots.length > 1
                  ? index
                    ? "Repeated in a clean browser"
                    : "First attempt"
                  : detail.marked
                    ? "At the end, with the element of the last step outlined"
                    : "At the end"
                : humanize(
                    name.includes("difference")
                      ? "what changed"
                      : name.includes("expected")
                        ? "saved picture"
                        : "compared picture",
                  );
            return (
              <figure key={name} className="grid content-start gap-1.5">
                <Shot runId={result.run_id} name={name} alt={caption} />
                <figcaption className="text-sm text-ink-3">
                  {caption}
                </figcaption>
              </figure>
            );
          })}
        </div>
      )}
      <EvidenceFiles
        runId={result.run_id}
        files={[
          ["Video", detail.video],
          ["Playwright trace", detail.trace],
          ["Request log", detail.log],
        ]}
      />
    </div>
  );
}
