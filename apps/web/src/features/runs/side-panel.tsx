import { Link } from "@tanstack/react-router";
import { ChevronLeft } from "lucide-react";
import type { ReactNode } from "react";
import { pagePath, plural } from "~/shared/lib/format";
import { SeverityMark, StatusIcon, statusLook } from "~/shared/ui/status";
import { pageKey, type RunModel, testStatus } from "./model";
import { artifactUrl, type Dataset, type RunSummary } from "./queries";
import { TestDetail } from "./test-detail";
import { WorkflowList } from "./workflows-view";

type Search = Record<string, unknown>;
const open =
  (change: { page?: string; test?: string }) => (previous: Search) => ({
    ...previous,
    ...change,
  });

const row =
  "flex w-full items-start gap-3 rounded-md px-2 py-2 text-left transition-colors hover:bg-tint";

function Frame({
  title,
  back,
  children,
}: {
  title: string;
  back?: Search;
  children: ReactNode;
}) {
  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex min-h-12 shrink-0 items-center gap-2 border-b border-line px-4 py-2">
        {back && (
          <Link
            to="."
            search={(previous: Search) => ({ ...previous, ...back })}
            aria-label="Back"
            className="-ml-1.5 grid size-7 shrink-0 place-items-center rounded-sm hover:bg-tint"
          >
            <ChevronLeft className="size-4" aria-hidden />
          </Link>
        )}
        <h2 className="min-w-0 font-medium leading-snug">{title}</h2>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-2">{children}</div>
    </div>
  );
}

function TestRow({
  runId,
  model,
  test,
}: {
  runId: string;
  model: RunModel;
  test: Dataset;
}) {
  const status = testStatus(model, test);
  const shot = model.outcomes.get(test.id)?.screenshot;
  return (
    <li>
      <Link to="." search={open({ test: test.id })} className={row}>
        <span className="relative h-10 w-14 shrink-0 rounded-sm border border-line bg-tint">
          {shot && (
            <img
              src={artifactUrl(runId, shot)}
              alt=""
              loading="lazy"
              className="size-full rounded-sm object-cover object-top"
            />
          )}
          <StatusIcon
            status={status}
            className="absolute -right-1.5 -top-1.5 ring-2 ring-surface"
          />
        </span>
        <span className="min-w-0">
          <span className="block leading-snug">{test.title}</span>
          <span className="text-sm text-ink-3">{statusLook(status).label}</span>
        </span>
      </Link>
    </li>
  );
}

function TestGroups({ runId, model }: { runId: string; model: RunModel }) {
  const groups = Map.groupBy(model.datasets, (item) => item.page_url ?? "");
  return (
    <div className="grid gap-4 pb-2">
      {[...groups].map(([page, tests]) => (
        <section key={page}>
          <h3 className="truncate px-2 pb-1 pt-2 font-mono text-xs text-ink-3">
            {pagePath(page)}
          </h3>
          <ul>
            {tests.map((test) => (
              <TestRow key={test.id} runId={runId} model={model} test={test} />
            ))}
          </ul>
        </section>
      ))}
    </div>
  );
}

const findingsOn = (model: RunModel, url: string) =>
  model.findings.filter(
    (item) => item.page_url === url || item.affected_pages?.includes(url),
  );

function PageRows({ model }: { model: RunModel }) {
  return (
    <ul>
      {(model.map.pages ?? []).map((page) => {
        if (!page.url) return null;
        const findings = findingsOn(model, page.url);
        const bugs = findings.filter(
          (item) => item.status === "verified",
        ).length;
        const checked = model.auditedPages.has(pageKey(page.url));
        return (
          <li key={page.url}>
            <Link to="." search={open({ page: page.url })} className={row}>
              <StatusIcon
                status={bugs ? "failed" : checked ? "passed" : "not_run"}
                className="mt-0.5"
              />
              <span className="min-w-0">
                <span className="block truncate font-mono text-sm">
                  {pagePath(page.url)}
                </span>
                <span className="text-sm text-ink-3">
                  {checked ? "Checked" : "Opened"}
                  {findings.length > 0 &&
                    `, ${plural(findings.length, "finding")}`}
                </span>
              </span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

function PageDetail({
  runId,
  model,
  url,
}: {
  runId: string;
  model: RunModel;
  url: string;
}) {
  const page = model.map.pages?.find((item) => item.url === url);
  const forms = model.forms.filter((item) => item.page_url === url);
  const tests = model.datasets.filter((item) => item.page_url === url);
  const revealed = (model.map.states ?? []).filter(
    (item) => item.page_url === url && item.effect === "revealed",
  );
  const findings = findingsOn(model, url);
  const facts = [
    ["Title", page?.title || "Missing"],
    ["Answered with", page?.status ? `HTTP ${page.status}` : "Unknown"],
    ["Links", page?.links],
    ["Buttons", page?.buttons],
    [
      "Forms",
      forms.map((form) => form.submit_label || "Unnamed").join(", ") || "None",
    ],
    [
      "Opened by clicking",
      revealed.map((item) => item.control?.name).join(", ") || "Nothing",
    ],
  ] as const;

  return (
    <div className="grid gap-5 p-2">
      <dl className="grid grid-cols-[auto_minmax(0,1fr)] gap-x-4 gap-y-1.5">
        {facts.map(([label, value]) => (
          <div key={label} className="contents">
            <dt className="text-ink-3">{label}</dt>
            <dd className="[overflow-wrap:anywhere]">{value ?? "Unknown"}</dd>
          </div>
        ))}
      </dl>
      {findings.length > 0 && (
        <section>
          <h3 className="mb-1 font-medium">Findings</h3>
          <ul className="-mx-2">
            {findings.map((finding) => (
              <li key={finding.id}>
                <Link
                  to="."
                  search={{ view: "findings", finding: finding.id }}
                  className={row}
                >
                  <span className="grid min-w-0 gap-0.5">
                    <span className="leading-snug">{finding.title}</span>
                    <span className="flex flex-wrap gap-x-3 text-sm text-ink-3">
                      <SeverityMark severity={finding.severity} />
                      {statusLook(finding.status).label}
                    </span>
                  </span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}
      {tests.length > 0 && (
        <section>
          <h3 className="mb-1 font-medium">Tests</h3>
          <ul className="-mx-2">
            {tests.map((test) => (
              <TestRow key={test.id} runId={runId} model={model} test={test} />
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}

/** Beside the map: the list of tests or pages, or one of them in detail. */
export function SidePanel({
  run,
  model,
  page,
  test,
}: {
  run: RunSummary;
  model: RunModel;
  page?: string;
  test?: string;
}) {
  const dataset = model.datasets.find((item) => item.id === test);
  if (dataset) {
    return (
      <Frame title={dataset.title} back={{ test: undefined }}>
        <div className="p-2">
          <TestDetail runId={run.id} model={model} dataset={dataset} />
        </div>
      </Frame>
    );
  }
  if (page && model.map.pages?.some((item) => item.url === page)) {
    return (
      <Frame title={pagePath(page)} back={{ page: undefined }}>
        <PageDetail runId={run.id} model={model} url={page} />
      </Frame>
    );
  }
  if (model.workflows.length) {
    return (
      <Frame title="Workflows">
        <WorkflowList
          workflows={model.workflows}
          selected={
            model.workflows.find((item) => item.status === "running")?.id
          }
        />
      </Frame>
    );
  }
  if (run.submits_forms && !(model.discovered && !model.datasets.length)) {
    return (
      <Frame title="Tests">
        {model.datasets.length ? (
          <TestGroups runId={run.id} model={model} />
        ) : (
          <p className="p-2 text-ink-2">Tests appear once forms are found.</p>
        )}
      </Frame>
    );
  }
  return (
    <Frame title="Pages">
      {model.map.pages?.length ? (
        <PageRows model={model} />
      ) : (
        <p className="p-2 text-ink-2">No pages recorded yet.</p>
      )}
    </Frame>
  );
}
