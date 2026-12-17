import type { RunEvent } from "~/shared/api/stream";
import { humanize, pagePath, plural } from "~/shared/lib/format";
import { explainError } from "./explain-error";
import type { RunModel } from "./model";
import { summaryOf } from "./workflows";

export type EventLine = { title: string; detail?: string; status?: string };

const PREDICTABLE: Record<string, string> = {
  StaleFormError: "The form changed while it was being tested",
};

const SIGN_INS: Record<string, string> = {
  signed_in: "Signed in. The run continues with this login",
  skipped: "Continued without signing in",
  timeout: "Nobody signed in, so the run went on as a visitor",
  cancelled: "Stopped while waiting for a sign-in",
  unsafe:
    "Did not ask for a sign-in, because the site cannot prove its identity",
  failed: "The site could not be opened to look for a sign-in",
};

/** One event in plain words. Null for bookkeeping that another line already covers. */
export function describeEvent(
  event: RunEvent,
  model: RunModel,
): EventLine | null {
  // biome-ignore lint/suspicious/noExplicitAny: payloads differ by kind and are only displayed
  const data = event.payload as any;
  const test = (id: string) =>
    model.datasets.find((item) => item.id === id)?.title ?? id;

  switch (event.kind) {
    case "page_opened":
      return { title: `Opened ${pagePath(data.page_url)}` };
    case "discovery":
      return {
        title: `Found ${plural(data.app_map?.pages?.length ?? data.pages?.length ?? 0, "page")} and ${plural(data.forms.length, "form")}`,
        detail: data.app_map?.pages
          ?.map((page: { url: string }) => pagePath(page.url))
          .join(", "),
      };
    case "datasets":
      return { title: `Prepared ${plural(data.datasets.length, "test")}` };
    case "plan":
      return data.dataset_id
        ? {
            title: `Testing: ${/^w\d+:/.test(data.dataset_id) ? data.summary : test(data.dataset_id)}`,
            detail: data.plan?.length ? data.summary : undefined,
            status: "running",
          }
        : { title: "No more tests to run", detail: data.summary };
    case "observation":
      return null;
    case "workflows":
      return {
        title: `Planned ${plural(data.workflows.length, "workflow")}`,
        detail: data.workflows
          .map((item: { name: string }) => item.name)
          .join(", "),
      };
    case "workflow_started":
      return {
        title: `Workflow started: ${data.workflow.name}`,
        detail: data.workflow.objective,
        status: "running",
      };
    case "navigation":
      return data.travel
        ? {
            title:
              data.travel.by === "nothing"
                ? `Could not go to ${pagePath(data.travel.to)}`
                : `Went to ${pagePath(data.travel.to)}`,
            detail:
              data.travel.by === "steps"
                ? `By clicking ${data.travel.steps.join(", then ")}`
                : undefined,
          }
        : null;
    case "workflow_report":
      return {
        title: `Workflow finished: ${data.workflow.name}`,
        status: data.workflow.status,
        detail: summaryOf(data.workflow),
      };
    case "case":
      // Tests of forms have a line of their own already.
      return model.datasets.some((item) => data.id.endsWith(`:${item.id}`))
        ? null
        : { title: data.title, status: data.status, detail: data.actual };
    case "scenario_result":
      return {
        title: test(data.dataset_id),
        status: data.status,
        detail: data.error
          ? (PREDICTABLE[data.error] ?? humanize(data.error))
          : data.input_prevented
            ? "The form refused the value before it could be sent"
            : undefined,
      };
    case "candidate":
      return {
        title: `Possible problem: ${data.title}`,
        detail: "Repeating it to be sure",
      };
    case "verification_started":
      return {
        title: `Checking again in a clean browser: ${test(data.dataset_id)}`,
      };
    case "finding":
      return { title: data.title, status: data.status, detail: data.actual };
    case "regression_executed":
      return {
        title: "Ran the generated regression test",
        detail:
          data.status === "failed_as_expected"
            ? "It fails on this problem, as it should"
            : humanize(data.status),
      };
    case "page_captured":
      return {
        title: `Checked ${pagePath(data.page_url)} at ${data.viewport} size`,
      };
    case "audit_observation":
      return { title: `Noticed: ${humanize(data.rule)}`, detail: data.detail };
    case "audit":
      return {
        title: `Page checks ${data.status === "completed" ? "finished" : "stopped early"}`,
        detail: data.reason ?? undefined,
      };
    case "plan_updated":
      return { title: "Adjusted the plan to rules the page revealed" };
    case "knowledge_used":
      return data.records.length
        ? {
            title: `Read ${plural(data.records.length, "passage")} of the project knowledge`,
            detail: data.records
              .map(
                (item: { ref: string; title: string; source: string }) =>
                  item.ref || item.title || item.source,
              )
              .join(", "),
          }
        : null;
    case "knowledge_unavailable":
      return {
        title: "Project knowledge could not be searched, so it was not used",
      };
    case "planner_failed":
      return {
        title: "The model gave no usable answer",
        detail: `Attempt ${data.attempt}`,
      };
    case "recovery":
      return {
        title: humanize(data.kind),
        detail: data.error
          ? (PREDICTABLE[data.error] ?? humanize(data.error))
          : undefined,
      };
    case "tool_failed":
      return data.phase === "verification"
        ? {
            title: "A repeat check could not finish",
            detail: humanize(data.error),
          }
        : null;
    case "sign_in_needed":
      return { title: "Waiting for a person to sign in", status: "running" };
    case "sign_in_problem":
      return { title: "The sign-in is not finished", detail: data.text };
    case "sign_in_done":
      return { title: SIGN_INS[data.result] ?? humanize(data.result) };
    case "paused":
      return { title: "Run paused", status: "paused" };
    case "completed":
      return {
        title: "Run ended",
        status: data.status,
        detail: data.error ? explainError(data.error) : undefined,
      };
    default:
      return { title: humanize(event.kind) };
  }
}
