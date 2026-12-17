import { describe, expect, it } from "vitest";
import {
  applyEvent,
  emptyModel,
  modelFromReport,
  progressOf,
} from "~/features/runs/model";
import type { RunSummary } from "~/features/runs/queries";
import {
  type CaseRow,
  exportUrl,
  nowOf,
  segmentsOf,
  summaryOf,
  type Workflow,
} from "~/features/runs/workflows";

const workflow = (id: string, more: Partial<Workflow> = {}) =>
  ({
    id,
    kind: "form",
    name: id,
    status: "waiting",
    reason: "",
    depends_on: [],
    counts: {},
    findings: [],
    ...more,
  }) as unknown as Workflow;
const row = (id: string, status: string) =>
  ({ id: `w1:${id}`, workflow: "w1", status }) as unknown as CaseRow;
const event = (kind: string, payload: object) => ({
  id: 1,
  kind,
  payload: payload as Record<string, unknown>,
  created_at: "",
});

describe("workflows of a live run", () => {
  const started = () =>
    [
      event("workflows", { workflows: [workflow("w1"), workflow("w2")] }),
      event("workflow_started", {
        workflow: workflow("w1", { status: "running" }),
        cases: [row("a", "planned"), row("b", "planned")],
      }),
      event("case", row("a", "passed")),
    ].reduce(applyEvent, emptyModel());

  it("counts the tests as they end", () => {
    const model = started();
    expect(model.workflows.map((item) => item.status)).toEqual([
      "running",
      "waiting",
    ]);
    expect(summaryOf(model.workflows[0] as Workflow)).toBe("1 of 2 tests done");
    const { done, total } = progressOf(model, {
      submits_forms: true,
    } as RunSummary);
    expect([done, total]).toEqual([1, 2]);
  });

  it("says where the run is, what is saved and what comes next", () => {
    const model = applyEvent(
      started(),
      event("navigation", {
        travel: { to: "http://x.test/a", by: "steps", steps: ["A"] },
        trail: [
          { result: "reached", target: "/a › New" },
          { result: "failed", target: "" },
        ],
      }),
    );
    const now = nowOf(model.workflows, model.cases.values(), model.lastCase);
    expect(model.place).toBe("/a › New");
    expect([now.active?.id, now.position, now.waiting]).toEqual(["w1", 1, 1]);
    expect(model.lastCase?.id).toBe("w1:a");
  });

  it("never counts a test that was left out as passed", () => {
    const model = applyEvent(
      started(),
      event("workflow_report", {
        workflow: workflow("w1", { status: "partial" }),
        cases: [row("a", "passed"), row("b", "skipped")],
      }),
    );
    const { segments } = segmentsOf(model.workflows);
    expect(segments.find((item) => item.label === "passed")?.count).toBe(1);
    expect(segments.find((item) => item.label === "left out")?.count).toBe(1);
  });
});

it("shows the counts of the stored report when the run has ended", () => {
  const model = modelFromReport({
    workflows: [workflow("w1", { counts: { failed: 2, blocked: 1 } })],
  });
  expect(segmentsOf(model.workflows)).toMatchObject({ done: 3, total: 3 });
});

it("exports exactly what the filters show", () => {
  expect(
    exportUrl("r", "csv", { q: "a&b", result: "failed", down: true }, "w1"),
  ).toBe(
    "/api/runs/r/cases/export/csv?workflow=w1&search=a%26b&status=failed&descending=true",
  );
  expect(exportUrl("r", "json", {})).toBe("/api/runs/r/cases/export/json");
});
