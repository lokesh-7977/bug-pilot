import {
  useMutation,
  useQuery,
  useQueryClient,
  useSuspenseQuery,
} from "@tanstack/react-query";
import { createFileRoute, Link, notFound } from "@tanstack/react-router";
import { Copy, Download, Pencil, Play, Trash2 } from "lucide-react";
import { useState } from "react";
import { z } from "zod";
import { ProjectRole } from "~/features/projects/project-role";
import { projectQuery } from "~/features/projects/queries";
import { ExecutionDetail } from "~/features/tests/execution-detail";
import { HealingPanel } from "~/features/tests/healing-panel";
import {
  KINDS,
  RISKS,
  refreshTests,
  type TestDetail,
  testQuery,
  testResultsQuery,
  testVersionsQuery,
} from "~/features/tests/queries";
import { RunTestsDialog } from "~/features/tests/run-tests-dialog";
import { SpecSummary } from "~/features/tests/spec-summary";
import { TestForm, type TestValues } from "~/features/tests/test-form";
import { ApiError, api, type Schemas, unwrap } from "~/shared/api/client";
import { downloadText } from "~/shared/lib/download";
import { humanize } from "~/shared/lib/format";
import { Button } from "~/shared/ui/button";
import { ConfirmDialog } from "~/shared/ui/confirm-dialog";
import {
  Notice,
  Page,
  PageHeader,
  Panel,
  PanelHeader,
  Skeleton,
} from "~/shared/ui/layout";
import { Status } from "~/shared/ui/status";
import { TabBar, tabStyle } from "~/shared/ui/tabs";
import { Time } from "~/shared/ui/time";
import { toast, toastError } from "~/shared/ui/toast";

const VIEWS = {
  steps: "Steps",
  results: "Results",
  versions: "Versions",
  code: "Code",
} as const;
type View = keyof typeof VIEWS;

export const Route = createFileRoute("/_app/tests/$testId")({
  validateSearch: z.object({
    view: z
      .enum(Object.keys(VIEWS) as [View, ...View[]])
      .optional()
      .catch(undefined),
    edit: z.boolean().optional().catch(undefined),
  }),
  loader: async ({ context, params }) => {
    try {
      const test = await context.queryClient.ensureQueryData(
        testQuery(params.testId),
      );
      await context.queryClient.ensureQueryData(projectQuery(test.project_id));
      return test;
    } catch (error) {
      if (error instanceof ApiError && error.status === 404) throw notFound();
      throw error;
    }
  },
  head: ({ loaderData }) => ({
    meta: [{ title: `${loaderData?.title ?? "Test"} | BugPilot` }],
  }),
  component: TestPage,
});

function TestPage() {
  const { testId } = Route.useParams();
  const { view = "steps", edit } = Route.useSearch();
  const navigate = Route.useNavigate();
  const client = useQueryClient();
  const { data: test } = useSuspenseQuery(testQuery(testId));
  const { data: project } = useSuspenseQuery(projectQuery(test.project_id));
  const [running, setRunning] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const path = { params: { path: { case_id: test.id } } };
  const refresh = () => refreshTests(client, test.project_id);

  const save = useMutation({
    mutationFn: (body: Partial<Schemas["CaseUpdate"]>) =>
      unwrap(
        api.PATCH("/tests/{case_id}", { ...path, body: { note: "", ...body } }),
      ),
    onSuccess: async () => {
      await refresh();
      await navigate({ search: {} });
    },
  });
  const remove = useMutation({
    mutationFn: () => unwrap(api.DELETE("/tests/{case_id}", path)),
    onSuccess: async () => {
      toast("Test deleted");
      await navigate({
        to: "/projects/$projectId",
        params: { projectId: test.project_id },
        search: { tab: "tests" },
      });
      client.removeQueries({ queryKey: ["tests", test.id] });
      await client.invalidateQueries({
        queryKey: ["projects", test.project_id],
      });
    },
    onError: toastError,
  });

  if (edit) {
    return (
      <Page className="max-w-3xl">
        <PageHeader title="Edit test" description={test.title} />
        <TestForm
          key={test.version}
          projectId={test.project_id}
          test={test}
          pending={save.isPending}
          error={save.error?.message}
          onSave={(values: TestValues) => save.mutate(values)}
          onCancel={() => navigate({ search: {} })}
        />
      </Page>
    );
  }

  return (
    <ProjectRole projectId={test.project_id}>
      <Page>
        <PageHeader
          title={test.title}
          description={
            <span className="flex flex-wrap items-center gap-x-5 gap-y-1.5 pt-1">
              <Status
                status={test.status === "approved" ? "ready" : test.status}
                className="font-medium text-ink"
              />
              <span>{KINDS[test.kind]}</span>
              <span>{RISKS[test.risk]}</span>
              <span>{humanize(test.priority)} priority</span>
              <Link
                to="/projects/$projectId"
                params={{ projectId: project.id }}
                search={{ tab: "tests" }}
                className="underline underline-offset-4 hover:text-ink"
              >
                {project.name}
              </Link>
            </span>
          }
          actions={
            <>
              <Button
                needs="approve"
                tone="ghost"
                size="icon"
                aria-label="Delete test"
                className="size-9"
                onClick={() => setDeleting(true)}
              >
                <Trash2 aria-hidden />
              </Button>
              <Button
                needs="write"
                onClick={() => navigate({ search: { edit: true } })}
              >
                <Pencil aria-hidden />
                Edit
              </Button>
              {test.status === "approved" ? (
                <Button
                  needs="approve"
                  pending={save.isPending}
                  onClick={() => save.mutate({ status: "disabled" })}
                >
                  Switch off
                </Button>
              ) : (
                <Button
                  needs="approve"
                  pending={save.isPending}
                  onClick={() =>
                    save.mutate({ status: "approved", status_reason: "" })
                  }
                >
                  Approve
                </Button>
              )}
              <Button
                needs="run"
                tone="solid"
                disabled={test.status === "rejected"}
                onClick={() => setRunning(true)}
              >
                <Play aria-hidden />
                Run
              </Button>
            </>
          }
        />
        {save.error && <Notice tone="error">{save.error.message}</Notice>}
        {test.status === "draft" && test.status_reason && (
          <Notice tone="warning">{test.status_reason}</Notice>
        )}
        {test.finding_id && (
          <p className="text-ink-2">
            This test watches{" "}
            <Link
              to="/findings/$findingId"
              params={{ findingId: test.finding_id }}
              className="font-medium text-ink underline underline-offset-4"
            >
              a finding
            </Link>
            . When it passes, the finding is resolved. When it fails again, the
            finding is opened again.
          </p>
        )}
        <HealingPanel projectId={test.project_id} caseId={test.id} />
        <TabBar label="Test">
          {(Object.keys(VIEWS) as View[]).map((key) => (
            <Link
              key={key}
              to="."
              search={{ view: key === "steps" ? undefined : key }}
              aria-current={view === key ? "page" : undefined}
              className={tabStyle(view === key)}
            >
              {VIEWS[key]}
            </Link>
          ))}
        </TabBar>
        {view === "steps" && <Steps test={test} />}
        {view === "results" && <Results test={test} />}
        {view === "versions" && <Versions test={test} />}
        {view === "code" && <CodeView test={test} />}
        {running && (
          <RunTestsDialog
            projectId={test.project_id}
            name={test.title}
            tests={[test]}
            open
            onOpenChange={setRunning}
          />
        )}
        <ConfirmDialog
          open={deleting}
          onOpenChange={setDeleting}
          title="Delete this test?"
          description="Its versions and results are deleted too. This cannot be undone."
          action="Delete test"
          pending={remove.isPending}
          onConfirm={() => remove.mutate()}
        />
      </Page>
    </ProjectRole>
  );
}

function Steps({ test }: { test: TestDetail }) {
  const reset = useMutation({
    mutationFn: () =>
      unwrap(
        api.DELETE("/tests/{case_id}/pictures", {
          params: { path: { case_id: test.id } },
        }),
      ),
    onSuccess: () => toast("The next run saves new pictures"),
    onError: toastError,
  });
  const compares =
    test.spec.kind === "browser" &&
    test.spec.steps.some((step) => step.action === "expect_screenshot");
  return (
    <Panel className="p-5">
      <SpecSummary spec={test.spec} />
      {compares && (
        <div className="mt-5 flex flex-wrap items-center justify-between gap-3 border-t border-line pt-4">
          <p className="text-ink-2">
            Did the page change on purpose? Forget the saved pictures.
          </p>
          <Button
            needs="approve"
            pending={reset.isPending}
            onClick={() => reset.mutate()}
          >
            Forget pictures
          </Button>
        </div>
      )}
    </Panel>
  );
}

function Results({ test }: { test: TestDetail }) {
  const results = useQuery(testResultsQuery(test.id));
  if (results.isPending) return <Skeleton className="h-40" />;
  if (results.error)
    return <Notice tone="error">{results.error.message}</Notice>;
  if (!results.data.length)
    return <p className="text-ink-2">This test has not been run yet.</p>;
  return (
    <Panel>
      {results.data.map((item, index) => (
        <details
          key={item.id}
          open={index === 0}
          className="border-t border-line px-4 py-3 first:border-t-0"
        >
          <summary className="flex cursor-pointer flex-wrap items-center gap-x-5 gap-y-1">
            <Status status={item.status} className="font-medium" />
            <Time value={item.created_at} />
            <span className="text-ink-3">Version {item.case_version}</span>
            {item.flaky && <span className="text-ink-2">Unstable</span>}
            <Link
              to="/runs/$runId"
              params={{ runId: item.run_id }}
              className="ml-auto underline underline-offset-4"
            >
              Open run
            </Link>
          </summary>
          <div className="pt-4">
            <ExecutionDetail result={item} />
          </div>
        </details>
      ))}
    </Panel>
  );
}

function Versions({ test }: { test: TestDetail }) {
  const client = useQueryClient();
  const versions = useQuery(testVersionsQuery(test.id));
  const restore = useMutation({
    mutationFn: (version: number) =>
      unwrap(
        api.POST("/tests/{case_id}/versions/{version}/restore", {
          params: { path: { case_id: test.id, version } },
        }),
      ),
    onSuccess: async () => {
      toast("Version restored");
      await refreshTests(client, test.project_id);
    },
    onError: toastError,
  });
  if (versions.isPending) return <Skeleton className="h-40" />;
  if (versions.error)
    return <Notice tone="error">{versions.error.message}</Notice>;
  return (
    <Panel>
      {versions.data.map((item) => (
        <details
          key={item.version}
          className="border-t border-line px-4 py-3 first:border-t-0"
        >
          <summary className="cursor-pointer">
            <span className="font-medium">Version {item.version}</span>
            <span className="text-ink-2">
              {" "}
              by {item.actor}, <Time value={item.created_at} />
              {item.note && `: ${item.note}`}
            </span>
          </summary>
          <div className="grid gap-4 pt-4">
            <SpecSummary spec={item.spec} />
            {item.version !== test.version && (
              <Button
                needs="write"
                className="justify-self-start"
                pending={
                  restore.isPending && restore.variables === item.version
                }
                onClick={() => restore.mutate(item.version)}
              >
                Use this version
              </Button>
            )}
          </div>
        </details>
      ))}
    </Panel>
  );
}

function CodeView({ test }: { test: TestDetail }) {
  const code = useQuery({
    queryKey: ["tests", test.id, "code"],
    queryFn: async () =>
      (await unwrap(
        api.GET("/tests/{case_id}/code", {
          params: { path: { case_id: test.id } },
        }),
      )) as { file: string; code: string },
  });
  if (code.isPending) return <Skeleton className="h-60" />;
  if (code.error) return <Notice tone="error">{code.error.message}</Notice>;
  const { file, code: text } = code.data;
  return (
    <Panel>
      <PanelHeader
        title={file}
        description="Python for pytest. It runs without BugPilot."
      >
        <div className="flex gap-2">
          <Button
            onClick={() =>
              navigator.clipboard.writeText(text).then(
                () => toast("Copied"),
                () => toast("The browser did not allow copying", "error"),
              )
            }
          >
            <Copy aria-hidden />
            Copy
          </Button>
          <Button onClick={() => downloadText(file, "text/x-python", text)}>
            <Download aria-hidden />
            Download
          </Button>
        </div>
      </PanelHeader>
      <pre className="overflow-x-auto p-4 font-mono text-sm">{text}</pre>
    </Panel>
  );
}
