import type { Schemas } from "~/shared/api/client";
import type { RunEvent } from "~/shared/api/stream";
import type { Segment } from "~/shared/ui/status";
import type {
  AuditObservation,
  Dataset,
  Finding,
  FormInfo,
  Outcome,
  RunReport,
  RunSummary,
  ScenarioResult,
} from "./queries";
import { type CaseRow, segmentsOf, type Workflow } from "./workflows";

/** Screenshots and checks are stored without the query, which may hold private values. */
export const pageKey = (url: string) => url.replace(/[?#].*$/, "");

/**
 * What a run has found so far, in one shape for every screen. A live run builds it from events;
 * a paused or finished run starts from the stored report, which also carries severity reviews.
 */
export type RunModel = {
  discovered: boolean;
  plan: string[];
  map: Schemas["AppMap"];
  forms: FormInfo[];
  datasets: Dataset[];
  results: Map<string, ScenarioResult>;
  outcomes: Map<string, Outcome>;
  findings: Finding[];
  audit: Schemas["AuditReport"] | null;
  /** Page URL to a screenshot of it. */
  shots: Map<string, string>;
  auditedPages: Set<string>;
  /** The page opened last while looking around, and how many were opened and wait. */
  opening: { page_url: string; number: number; waiting: number } | null;
  current: {
    datasetId: string;
    title?: string;
    phase: "testing" | "verifying";
  } | null;
  /** The queue. A live run also knows the tests of the workflows that started. */
  workflows: Workflow[];
  cases: Map<string, CaseRow>;
  /** The screen that was reached last, such as “/departments › Locations”. */
  place: string;
  /** The test that ended last. Everything up to it is stored, so a pause continues after it. */
  lastCase: CaseRow | null;
};

export const emptyModel = (): RunModel => ({
  discovered: false,
  plan: [],
  map: {},
  forms: [],
  datasets: [],
  results: new Map(),
  outcomes: new Map(),
  findings: [],
  audit: null,
  shots: new Map(),
  auditedPages: new Set(),
  opening: null,
  current: null,
  workflows: [],
  cases: new Map(),
  place: "",
  lastCase: null,
});

const isOutcome = (item: Outcome | AuditObservation): item is Outcome =>
  "dataset_id" in item;

export const splitEvidence = (finding: Finding) => ({
  outcomes: finding.evidence.filter(isOutcome),
  observations: finding.evidence.filter(
    (item) => !isOutcome(item),
  ) as AuditObservation[],
});

function addOutcome(model: RunModel, outcome: Outcome) {
  model.outcomes.set(outcome.dataset_id, outcome);
  if (!outcome.screenshot) return;
  const dataset = model.datasets.find((item) => item.id === outcome.dataset_id);
  const page = dataset?.page_url ?? outcome.url;
  model.shots.set(pageKey(page), outcome.screenshot);
}

export function modelFromReport(report: RunReport): RunModel {
  const model = emptyModel();
  model.discovered = Boolean(report.app_map?.pages);
  model.plan = report.plan ?? [];
  model.map = report.app_map ?? {};
  model.forms = report.forms ?? [];
  model.datasets = report.datasets ?? [];
  for (const result of report.scenario_results ?? []) {
    if (result.dataset_id) model.results.set(result.dataset_id, result);
  }
  for (const [url, name] of Object.entries(report.audit?.screenshots ?? {})) {
    model.shots.set(url, name);
  }
  for (const outcome of report.outcomes ?? []) addOutcome(model, outcome);
  model.findings = report.findings ?? [];
  model.audit = report.audit?.status ? report.audit : null;
  model.auditedPages = new Set(report.audit?.pages_audited ?? []);
  model.workflows = report.workflows ?? [];
  return model;
}

/** Put a workflow into the queue, and count its tests again. */
function putWorkflow(model: RunModel, workflow: Workflow) {
  const counts: Record<string, number> = {};
  for (const item of model.cases.values())
    if (item.workflow === workflow.id)
      counts[item.status] = (counts[item.status] ?? 0) + 1;
  const next = { ...workflow, counts };
  const index = model.workflows.findIndex((item) => item.id === workflow.id);
  if (index === -1) model.workflows.push(next);
  else model.workflows[index] = next;
}

function upsertFinding(model: RunModel, finding: Finding) {
  const index = model.findings.findIndex((item) => item.id === finding.id);
  if (index === -1) model.findings.push(finding);
  else model.findings[index] = finding;
}

export function applyEvent(
  model: RunModel,
  { kind, payload }: RunEvent,
): RunModel {
  const data = payload as never;
  switch (kind) {
    case "page_opened":
      model.opening = data as RunModel["opening"];
      model.current = null;
      break;
    case "discovery": {
      const found = data as { forms: FormInfo[]; app_map: RunModel["map"] };
      model.opening = null;
      model.discovered = true;
      model.forms = found.forms;
      model.map = found.app_map;
      break;
    }
    case "datasets":
      model.datasets = (data as { datasets: Dataset[] }).datasets;
      break;
    case "plan": {
      const decision = data as {
        dataset_id: string | null;
        summary?: string;
        plan: string[];
      };
      if (decision.plan.length) model.plan = decision.plan;
      model.current = decision.dataset_id
        ? {
            datasetId: decision.dataset_id,
            title: decision.summary,
            phase: "testing",
          }
        : null;
      break;
    }
    case "observation":
      addOutcome(model, data as Outcome);
      break;
    case "scenario_result": {
      const result = data as ScenarioResult;
      if (result.dataset_id) model.results.set(result.dataset_id, result);
      model.current = null;
      break;
    }
    case "verification_started":
      model.current = {
        datasetId: (data as { dataset_id: string }).dataset_id,
        phase: "verifying",
      };
      break;
    case "candidate":
      upsertFinding(model, data as Finding);
      break;
    case "finding":
      upsertFinding(model, data as Finding);
      model.current = null;
      break;
    case "page_captured": {
      const shot = data as {
        page_url: string;
        screenshot: string;
      };
      if (!model.shots.has(shot.page_url))
        model.shots.set(shot.page_url, shot.screenshot);
      model.auditedPages.add(shot.page_url);
      model.current = null;
      break;
    }
    case "audit":
      model.audit = data as RunModel["audit"];
      break;
    case "workflows":
      for (const item of (data as { workflows: Workflow[] }).workflows)
        putWorkflow(model, item);
      break;
    case "workflow_started":
    case "workflow_report": {
      const { workflow, cases } = data as {
        workflow: Workflow;
        cases: CaseRow[];
      };
      for (const item of cases) model.cases.set(item.id, item);
      putWorkflow(model, workflow);
      model.current = null;
      break;
    }
    case "case": {
      const item = data as CaseRow;
      model.cases.set(item.id, item);
      if (item.status !== "planned") model.lastCase = item;
      const owner = model.workflows.find(({ id }) => id === item.workflow);
      if (owner) putWorkflow(model, owner);
      break;
    }
    case "navigation": {
      const reached = (
        data as { trail: { result: string; target: string }[] }
      ).trail.findLast((step) => step.result === "reached");
      if (reached) model.place = reached.target;
      break;
    }
    case "paused":
    case "completed":
      return modelFromReport(data as RunReport);
  }
  return model;
}

export const modelFromEvents = (events: RunEvent[]) =>
  events.reduce(applyEvent, emptyModel());

export function testStatus(model: RunModel, dataset: Dataset) {
  if (model.current?.datasetId === dataset.id) return "running";
  return model.results.get(dataset.id)?.status ?? "not_run";
}

export type Progress = {
  unit: "test" | "page";
  done: number;
  total: number;
  segments: Segment[];
};

const count = (values: string[], ...wanted: string[]) =>
  values.filter((value) => wanted.includes(value)).length;

/** A run that tests forms counts tests; a run that only checks pages counts pages. */
export function progressOf(model: RunModel, run: RunSummary): Progress {
  // The checks of pages have no test of their own until they end.
  const tested = model.workflows.filter((item) => item.kind !== "quality");
  if (run.submits_forms && tested.length)
    return { unit: "test", ...segmentsOf(tested) };
  if (!run.submits_forms) {
    const total = Math.min(model.map.pages?.length ?? 0, run.budget.max_pages);
    const done = Math.min(model.auditedPages.size, total);
    const label = done === 1 ? "page checked" : "pages checked";
    return {
      unit: "page",
      done,
      total,
      segments: [{ tone: "pass", count: done, label }],
    };
  }
  const statuses = [...model.results.values()].map(
    (item) => item.status ?? "uncertain",
  );
  const passed = count(statuses, "passed");
  const failed = count(statuses, "failed");
  return {
    unit: "test",
    done: statuses.length,
    total: Math.max(
      statuses.length,
      Math.min(model.datasets.length, run.budget.max_scenarios),
    ),
    segments: [
      { tone: "pass", count: passed, label: "passed" },
      { tone: "fail", count: failed, label: "failed" },
      {
        tone: "blocked",
        count: statuses.length - passed - failed,
        label: "unclear",
      },
    ],
  };
}
