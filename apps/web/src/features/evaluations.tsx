import { useMutation, useQuery } from "@tanstack/react-query";
import { useState } from "react";
import { z } from "zod";
import { api, unwrap } from "~/shared/api/client";
import { Button } from "~/shared/ui/button";
import { Notice, Panel, PanelHeader } from "~/shared/ui/layout";

const datasets = {
  rag: "Project search (RAG)",
  development: "Components, development cases",
  validation: "Components, validation cases",
  adversarial: "Components, adversarial cases",
  holdout: "Components, holdout cases",
  all: "Components, all cases",
} as const;
type DatasetName = keyof typeof datasets;

const components: Record<string, string> = {
  found: "Answer is in the first 2,000 characters",
  first: "Answer is in the first result",
  answered: "Finds something when there is an answer",
  refused: "Finds nothing when there is no answer",
  isolated: "Shows no text of another project",
  found_without_vectors: "Answer found without the vector store",
};

const Report = z.object({
  digest: z.string(),
  cost_usd: z.number(),
  version: z.number(),
  cases: z.array(
    z.object({
      id: z.string(),
      task: z.string(),
      passed: z.boolean(),
      ms: z.number(),
    }),
  ),
});

export function Evaluations({ projectId }: { projectId: string }) {
  const path = { project_id: projectId };
  const [dataset, setDataset] = useState<DatasetName>("rag");
  const history = useQuery({
    queryKey: ["projects", projectId, "evaluations"],
    queryFn: () =>
      unwrap(
        api.GET("/projects/{project_id}/v1/evaluations", { params: { path } }),
      ),
    refetchInterval: (q) =>
      q.state.data?.some((j) => ["queued", "running"].includes(j.status))
        ? 2000
        : false,
  });
  const action = useMutation({
    mutationFn: (id: string) =>
      id
        ? unwrap(
            api.POST("/projects/{project_id}/v1/evaluations/{job_id}/cancel", {
              params: { path: { ...path, job_id: id } },
            }),
          )
        : unwrap(
            api.POST("/projects/{project_id}/v1/evaluations", {
              params: { path, query: { dataset } },
            }),
          ),
    onSuccess: () => history.refetch(),
  });
  return (
    <Panel>
      <PanelHeader
        title="Evaluations"
        description="Measures the search and the rules of BugPilot itself with labelled cases. No paid model calls."
      />
      <div className="flex items-center gap-3 p-4">
        <select
          aria-label="Dataset"
          className="rounded border p-2"
          value={dataset}
          onChange={(e) => setDataset(e.target.value as DatasetName)}
        >
          {Object.entries(datasets).map(([name, label]) => (
            <option key={name} value={name}>
              {label}
            </option>
          ))}
        </select>
        <Button pending={action.isPending} onClick={() => action.mutate("")}>
          Run evaluation
        </Button>
      </div>
      {(history.error || action.error) && (
        <Notice tone="error">{(history.error || action.error)?.message}</Notice>
      )}
      {history.isLoading && <p className="p-4">Loading history…</p>}
      {history.data?.length === 0 && (
        <p className="p-4">No evaluations recorded for this project.</p>
      )}
      {history.data?.map((job, index) => {
        const report = Report.safeParse(job.report).data;
        const previous = report
          ? history.data
              .slice(index + 1)
              .find(
                (other) =>
                  other.report?.digest === report.digest &&
                  other.report?.version === report.version,
              )
          : undefined;
        return (
          <section key={job.id} className="border-t p-4">
            <h3 className="font-semibold">
              {datasets[job.dataset as DatasetName] ?? job.dataset} ·{" "}
              {job.status}
            </h3>
            <p className="text-sm">{new Date(job.created).toLocaleString()}</p>
            {report && (
              <p className="mt-2 text-sm">
                Gate v{report.version} ·{" "}
                {report.cases.filter((c) => c.passed).length} of{" "}
                {report.cases.length} passed ·{" "}
                {report.cases.reduce((total, c) => total + c.ms, 0).toFixed(1)}{" "}
                ms in checks · ${report.cost_usd.toFixed(2)}
              </p>
            )}
            {previous && (
              <p className="text-sm">
                Compared with {new Date(previous.created).toLocaleString()} on
                the same dataset
              </p>
            )}
            {["queued", "running"].includes(job.status) && (
              <Button onClick={() => action.mutate(job.id)}>Cancel</Button>
            )}
            {job.metrics && (
              <table className="my-3 w-full text-left text-sm">
                <thead>
                  <tr>
                    <th>Component</th>
                    <th>Passed</th>
                    <th>Rate</th>
                    <th>95% interval</th>
                    {previous && <th>Change</th>}
                  </tr>
                </thead>
                <tbody>
                  {Object.entries(job.metrics).map(([name, m]) => (
                    <tr key={name}>
                      <td>{components[name] ?? name}</td>
                      <td>
                        {m.passed} / {m.total}
                      </td>
                      <td>
                        {m.rate == null
                          ? "Unavailable"
                          : (100 * m.rate).toFixed(1) + "%"}
                      </td>
                      <td>
                        {m.ci95
                          ?.map((x) => (100 * x).toFixed(1) + "%")
                          .join(" – ") ?? "Unavailable"}
                      </td>
                      {previous && (
                        <td>
                          {m.rate != null &&
                          previous.metrics?.[name]?.rate != null
                            ? (
                                (m.rate - previous.metrics[name].rate) *
                                100
                              ).toFixed(1) + " pp"
                            : "Unavailable"}
                        </td>
                      )}
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
            {report && (
              <>
                <details className="my-3">
                  <summary className="cursor-pointer">Case results</summary>
                  <div className="max-h-72 overflow-auto">
                    <table className="w-full text-left text-sm">
                      <thead>
                        <tr>
                          <th>Case</th>
                          <th>Component</th>
                          <th>Outcome</th>
                          <th>Time</th>
                        </tr>
                      </thead>
                      <tbody>
                        {[...report.cases]
                          .sort((a, b) => Number(a.passed) - Number(b.passed))
                          .map((c) => (
                            <tr key={c.id}>
                              <td>{c.id}</td>
                              <td>{components[c.task] ?? c.task}</td>
                              <td>{c.passed ? "Passed" : "Failed"}</td>
                              <td>{c.ms.toFixed(2)} ms</td>
                            </tr>
                          ))}
                      </tbody>
                    </table>
                  </div>
                </details>
                <div className="flex flex-wrap gap-3 text-sm">
                  Download
                  {["json", "csv", "junit", "markdown"].map((kind) => (
                    <a
                      key={kind}
                      download
                      className="underline"
                      href={`/api/projects/${projectId}/v1/evaluations/${job.id}/export/${kind}`}
                    >
                      {kind.toUpperCase()}
                    </a>
                  ))}
                </div>
              </>
            )}
          </section>
        );
      })}
    </Panel>
  );
}
